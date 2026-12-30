package com.guitartab.studio;

import android.app.Activity;
import android.content.ContentValues;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.webkit.JavascriptInterface;
import android.widget.Toast;
import android.util.Base64;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/**
 * 暴露给离线网页的 Android JS 桥。
 *
 * 网页里 TXT / JSON 导出通过 {@link #saveText(String, String)} 直接写入手机，
 * 避免 WebView 不支持 Blob 下载的问题。Java 方法在 WebView 的 JS 线程调用，
 * 文件写操作放到后台线程执行。
 */
public final class LocalBridge {

    private final MainActivity activity;

    LocalBridge(MainActivity activity) {
        this.activity = activity;
    }

    @JavascriptInterface
    public void toast(final String message) {
        final String text = message == null ? "" : message;
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                Toast.makeText(activity, text, Toast.LENGTH_SHORT).show();
            }
        });
    }

    @JavascriptInterface
    public void saveText(final String filename, final String text) {
        final String safeName = sanitize(filename);
        final byte[] payload = (text == null ? "" : text).getBytes(StandardCharsets.UTF_8);
        new Thread(new Runnable() {
            @Override
            public void run() {
                String where;
                try {
                    where = writeToDownloads(safeName, payload);
                } catch (IOException error) {
                    where = null;
                }
                final String location = where;
                activity.runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (location == null) {
                            Toast.makeText(activity, "导出失败：无法写入下载目录", Toast.LENGTH_LONG).show();
                        } else {
                            Toast.makeText(activity, "已保存：" + location, Toast.LENGTH_LONG).show();
                        }
                    }
                });
            }
        }, "gts-export").start();
    }

    @JavascriptInterface
    public void saveBase64(final String filename, final String base64, final String mime) {
        final String safeName = sanitize(filename);
        final String safeMime = mime == null || mime.trim().isEmpty() ? "application/octet-stream" : mime.trim();
        final byte[] payload;
        try {
            payload = Base64.decode(base64 == null ? "" : base64, Base64.DEFAULT);
        } catch (IllegalArgumentException error) {
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    Toast.makeText(activity, "导出失败：文件数据无效", Toast.LENGTH_LONG).show();
                }
            });
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                String where;
                try {
                    where = writeToDownloads(safeName, payload, safeMime);
                } catch (IOException error) {
                    where = null;
                }
                final String location = where;
                activity.runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (location == null) {
                            Toast.makeText(activity, "导出失败：无法写入下载目录", Toast.LENGTH_LONG).show();
                        } else {
                            Toast.makeText(activity, "已保存：" + location, Toast.LENGTH_LONG).show();
                        }
                    }
                });
            }
        }, "gts-export").start();
    }

    @JavascriptInterface
    public String appInfo() {
        return "GuitarTabStudio/3.1 offline";
    }

    @JavascriptInterface
    public String getPendingShare() {
        String pending = activity.consumePendingShare();
        return pending == null ? "" : pending;
    }

    @JavascriptInterface
    public void startNativeRecord() {
        activity.startNativeRecordFromJs();
    }

    @JavascriptInterface
    public void stopNativeRecord() {
        activity.stopNativeRecordFromJs();
    }

    @JavascriptInterface
    public void cancelNativeRecord() {
        activity.cancelNativeRecordFromJs();
    }

    @JavascriptInterface
    public double getNativeRecordLevel() {
        return activity.getNativeRecordLevel();
    }

    @JavascriptInterface
    public boolean isNativeRecording() {
        return activity.isNativeRecording();
    }

    private String writeToDownloads(String name, byte[] payload) throws IOException {
        return writeToDownloads(name, payload, null);
    }

    private String writeToDownloads(String name, byte[] payload, String requestedMime) throws IOException {
        String mime = requestedMime;
        if (mime == null || mime.isEmpty()) {
            if (name.endsWith(".pdf")) {
                mime = "application/pdf";
            } else if (name.endsWith(".json")) {
                mime = "application/json";
            } else {
                mime = "text/plain";
            }
        }
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/GuitarTab");
            Uri uri = activity.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri == null) {
                throw new IOException("insert failed");
            }
            try (OutputStream output = activity.getContentResolver().openOutputStream(uri)) {
                if (output == null) {
                    throw new IOException("open stream failed");
                }
                output.write(payload);
            }
            return "下载/GuitarTab/" + name;
        }
        File directory = activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        if (directory == null) {
            throw new IOException("external files dir unavailable");
        }
        File targetDir = new File(directory, "GuitarTab");
        if (!targetDir.exists() && !targetDir.mkdirs()) {
            throw new IOException("mkdir failed");
        }
        File target = new File(targetDir, name);
        try (FileOutputStream output = new FileOutputStream(target)) {
            output.write(payload);
        }
        return target.getAbsolutePath();
    }

    private static String sanitize(String filename) {
        String value = filename == null ? "" : filename.trim();
        if (value.isEmpty()) {
            value = "guitartab.txt";
        }
        value = value.replaceAll("[^A-Za-z0-9._\\-\\u4e00-\\u9fff]+", "_");
        if (value.length() > 120) {
            String suffix = value.length() > 5 ? value.substring(value.lastIndexOf('.')) : "";
            value = value.substring(0, Math.max(1, 120 - suffix.length())) + suffix;
        }
        return value;
    }
}
