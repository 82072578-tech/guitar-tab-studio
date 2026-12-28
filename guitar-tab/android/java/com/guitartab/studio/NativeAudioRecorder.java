package com.guitartab.studio;

import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;

/**
 * 原生 Android AudioRecord 录音器（输出 16-bit PCM 单声道 WAV）。
 *
 * 用于绕过部分 OEM WebView 中 getUserMedia / MediaRecorder 无声、解码失败或编码不兼容的问题。
 */
final class NativeAudioRecorder {

    static final int MAX_RECORD_SECONDS = 300;
    static final long MAX_RECORD_BYTES = 60L * 1024L * 1024L;
    static final double MIN_RECORD_SECONDS = 0.08;
    private static final int[] CANDIDATE_RATES = new int[] { 22050, 44100, 48000, 16000 };
    private static final int HEADER_BYTES = 44;

    interface Callback {
        void onAutoStop();
        void onError(String message);
    }

    static final class RecordResult {
        final File file;
        final double durationSec;
        final long bytes;
        final float maxPeak;
        final int sampleRate;

        RecordResult(File file, double durationSec, long bytes, float maxPeak, int sampleRate) {
            this.file = file;
            this.durationSec = durationSec;
            this.bytes = bytes;
            this.maxPeak = maxPeak;
            this.sampleRate = sampleRate;
        }
    }

    private final Object lock = new Object();
    private final Callback callback;
    private volatile boolean recording = false;
    private volatile boolean stopRequested = false;
    private volatile float currentLevel = 0f;
    private volatile float maxPeak = 0f;
    private volatile long dataBytes = 0L;
    private volatile int sampleRate = 22050;
    private volatile long startedAtMs = 0L;
    private AudioRecord audioRecord;
    private Thread worker;
    private File outputFile;
    private boolean autoStopped = false;

    NativeAudioRecorder(Callback callback) {
        this.callback = callback;
    }

    boolean isRecording() {
        return recording;
    }

    float getCurrentLevel() {
        return recording ? currentLevel : 0f;
    }

    int getSampleRate() {
        return sampleRate;
    }

    void start(File targetFile) throws IOException {
        synchronized (lock) {
            if (recording) {
                return;
            }
            outputFile = targetFile;
            currentLevel = 0f;
            maxPeak = 0f;
            dataBytes = 0L;
            stopRequested = false;
            autoStopped = false;

            int chosenRate = 0;
            int chosenBuf = 0;
            AudioRecord candidate = null;
            for (int rate : CANDIDATE_RATES) {
                int minBuf = AudioRecord.getMinBufferSize(
                        rate,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT
                );
                if (minBuf <= 0) {
                    continue;
                }
                int bufferSize = Math.max(minBuf * 2, rate / 5 * 2);
                AudioRecord probe = null;
                try {
                    probe = new AudioRecord(
                            MediaRecorder.AudioSource.MIC,
                            rate,
                            AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT,
                            bufferSize
                    );
                    if (probe.getState() == AudioRecord.STATE_INITIALIZED) {
                        candidate = probe;
                        chosenRate = rate;
                        chosenBuf = bufferSize;
                        break;
                    }
                } catch (IllegalArgumentException | SecurityException ignored) {
                    if (probe != null) {
                        try {
                            probe.release();
                        } catch (Exception releaseIgnored) {
                            /* 忽略 */
                        }
                    }
                    probe = null;
                }
                if (probe != null) {
                    try {
                        probe.release();
                    } catch (Exception releaseIgnored) {
                        /* 忽略 */
                    }
                }
            }

            if (candidate == null) {
                throw new IOException("无法初始化系统麦克风，请确认已授权录音权限且未被其他应用占用。");
            }

            File parent = targetFile.getParentFile();
            if (parent != null && !parent.exists() && !parent.mkdirs()) {
                candidate.release();
                throw new IOException("无法创建录音临时目录。");
            }

            try (FileOutputStream initOut = new FileOutputStream(targetFile)) {
                initOut.write(new byte[HEADER_BYTES]);
            } catch (IOException ioError) {
                candidate.release();
                throw ioError;
            }

            try {
                candidate.startRecording();
            } catch (IllegalStateException startError) {
                candidate.release();
                safeDelete(targetFile);
                throw new IOException("无法启动麦克风录音：" + startError.getMessage());
            }

            audioRecord = candidate;
            sampleRate = chosenRate;
            startedAtMs = System.currentTimeMillis();
            recording = true;
            final int readChunkSize = Math.max(2048, chosenBuf / 2);
            final AudioRecord activeRecord = candidate;
            final File activeFile = targetFile;
            worker = new Thread(new Runnable() {
                @Override
                public void run() {
                    recordLoop(activeRecord, activeFile, readChunkSize);
                }
            }, "gts-native-mic");
            worker.setDaemon(true);
            worker.start();
        }
    }

    private void recordLoop(AudioRecord record, File targetFile, int chunkBytes) {
        byte[] buffer = new byte[chunkBytes - (chunkBytes % 2)];
        FileOutputStream out = null;
        try {
            out = new FileOutputStream(targetFile, true);
            while (!stopRequested) {
                int read = record.read(buffer, 0, buffer.length);
                if (read > 0) {
                    int even = read - (read % 2);
                    if (even > 0) {
                        long remaining = MAX_RECORD_BYTES - dataBytes;
                        if (remaining <= 0) {
                            triggerAutoStop();
                            break;
                        }
                        int toWrite = (int) Math.min(even, remaining);
                        toWrite -= (toWrite % 2);
                        if (toWrite > 0) {
                            out.write(buffer, 0, toWrite);
                            dataBytes += toWrite;
                            updateLevels(buffer, toWrite);
                        }
                    }
                    long elapsedMs = System.currentTimeMillis() - startedAtMs;
                    if (dataBytes >= MAX_RECORD_BYTES || elapsedMs >= MAX_RECORD_SECONDS * 1000L) {
                        triggerAutoStop();
                        break;
                    }
                } else if (read < 0) {
                    if (!stopRequested) {
                        emitError("麦克风读取失败（错误码 " + read + "），请检查设备或权限。");
                        triggerAutoStop();
                    }
                    break;
                }
            }
            out.flush();
        } catch (IOException error) {
            if (!stopRequested) {
                emitError("写入录音文件失败：" + error.getMessage());
                triggerAutoStop();
            }
        } finally {
            if (out != null) {
                try {
                    out.close();
                } catch (IOException ignored) {
                    /* 忽略 */
                }
            }
            try {
                if (record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                    record.stop();
                }
            } catch (IllegalStateException ignored) {
                /* 忽略 */
            }
            try {
                record.release();
            } catch (Exception ignored) {
                /* 忽略 */
            }
        }
    }

    private void updateLevels(byte[] pcm, int length) {
        int samples = length / 2;
        if (samples <= 0) {
            return;
        }
        int peakInt = 0;
        double sumSq = 0.0;
        for (int i = 0; i < length - 1; i += 2) {
            short value = (short) ((pcm[i] & 0xFF) | ((pcm[i + 1] & 0xFF) << 8));
            int absVal = value < 0 ? -value : value;
            if (absVal > peakInt) {
                peakInt = absVal;
            }
            double norm = value / 32768.0;
            sumSq += norm * norm;
        }
        float peak = Math.min(1f, peakInt / 32768f);
        float rms = Math.min(1f, (float) Math.sqrt(sumSq / samples));
        float level = Math.max(peak * 0.85f, Math.min(1f, rms * 2.2f));
        currentLevel = level;
        if (peak > maxPeak) {
            maxPeak = peak;
        }
    }

    private void triggerAutoStop() {
        boolean notify = false;
        synchronized (lock) {
            if (!autoStopped) {
                autoStopped = true;
                notify = true;
            }
        }
        if (notify && callback != null) {
            callback.onAutoStop();
        }
    }

    private void emitError(String message) {
        if (callback != null) {
            callback.onError(message);
        }
    }

    RecordResult stop() throws IOException {
        Thread threadToJoin;
        File file;
        int sr;
        synchronized (lock) {
            if (!recording && outputFile == null) {
                throw new IOException("当前没有正在进行的录音。");
            }
            stopRequested = true;
            threadToJoin = worker;
            worker = null;
            file = outputFile;
            sr = sampleRate;
            recording = false;
            audioRecord = null;
        }
        if (threadToJoin != null && threadToJoin != Thread.currentThread()) {
            try {
                threadToJoin.join(2500);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        currentLevel = 0f;
        if (file == null || !file.exists()) {
            throw new IOException("录音文件未生成，请重试。");
        }
        long payloadBytes = dataBytes;
        double durationSec = sr > 0 ? payloadBytes / (double) (sr * 2) : 0.0;
        if (payloadBytes <= 0 || durationSec < MIN_RECORD_SECONDS) {
            safeDelete(file);
            outputFile = null;
            throw new IOException("录音过短或为空，请至少录制 0.1 秒后再试。");
        }
        writeWavHeader(file, sr, 1, 16, payloadBytes);
        outputFile = null;
        return new RecordResult(file, durationSec, file.length(), maxPeak, sr);
    }

    void cancel() {
        Thread threadToJoin;
        File file;
        synchronized (lock) {
            stopRequested = true;
            threadToJoin = worker;
            worker = null;
            file = outputFile;
            outputFile = null;
            recording = false;
            audioRecord = null;
        }
        if (threadToJoin != null && threadToJoin != Thread.currentThread()) {
            try {
                threadToJoin.join(2500);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        currentLevel = 0f;
        maxPeak = 0f;
        dataBytes = 0L;
        safeDelete(file);
    }

    private static void writeWavHeader(File file, int sampleRate, int channels, int bitsPerSample, long dataLength)
            throws IOException {
        int blockAlign = channels * (bitsPerSample / 8);
        long byteRate = (long) sampleRate * blockAlign;
        long riffSize = 36L + dataLength;
        byte[] header = new byte[HEADER_BYTES];
        writeAscii(header, 0, "RIFF");
        writeLeInt(header, 4, riffSize);
        writeAscii(header, 8, "WAVE");
        writeAscii(header, 12, "fmt ");
        writeLeInt(header, 16, 16L);
        writeLeShort(header, 20, 1);
        writeLeShort(header, 22, channels);
        writeLeInt(header, 24, sampleRate);
        writeLeInt(header, 28, byteRate);
        writeLeShort(header, 32, blockAlign);
        writeLeShort(header, 34, bitsPerSample);
        writeAscii(header, 36, "data");
        writeLeInt(header, 40, dataLength);
        try (RandomAccessFile raf = new RandomAccessFile(file, "rw")) {
            raf.seek(0);
            raf.write(header);
        }
    }

    private static void writeAscii(byte[] target, int offset, String value) {
        for (int i = 0; i < value.length(); i += 1) {
            target[offset + i] = (byte) value.charAt(i);
        }
    }

    private static void writeLeShort(byte[] target, int offset, int value) {
        target[offset] = (byte) (value & 0xFF);
        target[offset + 1] = (byte) ((value >> 8) & 0xFF);
    }

    private static void writeLeInt(byte[] target, int offset, long value) {
        target[offset] = (byte) (value & 0xFF);
        target[offset + 1] = (byte) ((value >> 8) & 0xFF);
        target[offset + 2] = (byte) ((value >> 16) & 0xFF);
        target[offset + 3] = (byte) ((value >> 24) & 0xFF);
    }

    private static void safeDelete(File file) {
        if (file != null && file.exists()) {
            //noinspection ResultOfMethodCallIgnored
            file.delete();
        }
    }
}
