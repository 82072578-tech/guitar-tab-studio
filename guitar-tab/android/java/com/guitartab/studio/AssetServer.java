package com.guitartab.studio;

import android.content.res.AssetManager;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 极简本地静态资源服务器（仅监听 127.0.0.1，随机端口）。
 *
 * APK 内 WebView 通过 http://127.0.0.1:&lt;port&gt;/ 访问 assets/www，
 * 从而获得 secure-context（录音可用）以及正常的 fetch/XHR 同源行为。
 * 只支持 GET/HEAD，不做目录列表，路径禁止包含 ".."。
 */
final class AssetServer {

    private static final String ASSET_ROOT = "www/";
    private static final String RECORDING_PREFIX = "/_recording/";
    private static final int WORKERS = 4;

    private final AssetManager assets;
    private ServerSocket serverSocket;
    private ExecutorService pool;
    private volatile boolean running;
    private volatile String activeRecordingToken;
    private volatile File activeRecordingFile;

    AssetServer(AssetManager assets) {
        this.assets = assets;
    }

    void setRecording(String token, File file) {
        this.activeRecordingToken = token;
        this.activeRecordingFile = file;
    }

    void clearRecording() {
        this.activeRecordingToken = null;
        this.activeRecordingFile = null;
    }

    /** 启动服务器并返回监听端口；失败抛出 IOException。 */
    int start() throws IOException {
        serverSocket = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        pool = Executors.newFixedThreadPool(WORKERS, new java.util.concurrent.ThreadFactory() {
            @Override
            public Thread newThread(Runnable runnable) {
                Thread thread = new Thread(runnable, "gts-asset");
                thread.setDaemon(true);
                return thread;
            }
        });
        running = true;
        Thread acceptor = new Thread(new Runnable() {
            @Override
            public void run() {
                acceptLoop();
            }
        }, "gts-asset-accept");
        acceptor.setDaemon(true);
        acceptor.start();
        return serverSocket.getLocalPort();
    }

    void stop() {
        running = false;
        if (serverSocket != null) {
            try {
                serverSocket.close();
            } catch (IOException ignored) {
                /* 关闭时忽略 */
            }
        }
        if (pool != null) {
            pool.shutdownNow();
        }
    }

    private void acceptLoop() {
        while (running) {
            try {
                final Socket socket = serverSocket.accept();
                pool.execute(new Runnable() {
                    @Override
                    public void run() {
                        handle(socket);
                    }
                });
            } catch (IOException error) {
                if (running) {
                    break;
                }
            }
        }
    }

    private void handle(Socket socket) {
        try {
            socket.setSoTimeout(30000);
            InputStream input = socket.getInputStream();
            String requestLine = readLine(input);
            if (requestLine == null || requestLine.isEmpty()) {
                return;
            }
            String[] parts = requestLine.split(" ");
            if (parts.length < 2) {
                respond(socket, 400, "Bad Request", "text/plain; charset=utf-8", new byte[] { 'B', 'a', 'd' });
                return;
            }
            String method = parts[0];
            String target = parts[1];
            if (!"GET".equals(method) && !"HEAD".equals(method)) {
                respond(socket, 405, "Method Not Allowed", "text/plain; charset=utf-8", "Method Not Allowed".getBytes("UTF-8"));
                return;
            }
            // 读掉请求头，避免连接复用问题（本服务器固定 Connection: close）。
            String line;
            do {
                line = readLine(input);
            } while (line != null && !line.isEmpty());

            String path = target;
            int query = path.indexOf('?');
            if (query >= 0) {
                path = path.substring(0, query);
            }
            int fragment = path.indexOf('#');
            if (fragment >= 0) {
                path = path.substring(0, fragment);
            }
            if (path.startsWith(RECORDING_PREFIX)) {
                serveRecording(socket, method, path);
                return;
            }
            String asset = resolveAsset(path);
            byte[] body;
            try {
                body = readAsset(asset);
            } catch (FileNotFoundException missing) {
                respond(socket, 404, "Not Found", "text/plain; charset=utf-8", "Not Found".getBytes("UTF-8"));
                return;
            }
            String mime = mimeType(asset);
            if ("HEAD".equals(method)) {
                respondHeadersOnly(socket, 200, "OK", mime, body.length);
            } else {
                respond(socket, 200, "OK", mime, body);
            }
        } catch (IOException ignored) {
            /* 单请求失败不影响服务器 */
        } finally {
            try {
                socket.close();
            } catch (IOException ignored) {
                /* 忽略 */
            }
        }
    }

    private void serveRecording(Socket socket, String method, String path) throws IOException {
        String token = activeRecordingToken;
        File file = activeRecordingFile;
        String expected = token == null ? null : RECORDING_PREFIX + token + ".wav";
        if (expected == null || !expected.equals(path) || file == null || !file.isFile()) {
            respond(socket, 404, "Not Found", "text/plain; charset=utf-8", "Not Found".getBytes("UTF-8"));
            return;
        }
        if ("HEAD".equals(method)) {
            respondHeadersOnly(socket, 200, "OK", "audio/wav", (int) Math.min(Integer.MAX_VALUE, file.length()));
            return;
        }
        byte[] body;
        try (FileInputStream stream = new FileInputStream(file);
             ByteArrayOutputStream buffer = new ByteArrayOutputStream((int) Math.min(1024 * 1024, Math.max(1024, file.length())))) {
            byte[] chunk = new byte[64 * 1024];
            int read;
            while ((read = stream.read(chunk)) > 0) {
                buffer.write(chunk, 0, read);
            }
            body = buffer.toByteArray();
        }
        respond(socket, 200, "OK", "audio/wav", body);
    }

    private String resolveAsset(String path) throws FileNotFoundException {
        String normalized = path == null ? "/" : path.trim();
        if (normalized.isEmpty() || "/".equals(normalized) || "/index.html".equals(normalized)) {
            return ASSET_ROOT + "index.html";
        }
        if (normalized.charAt(0) != '/') {
            normalized = "/" + normalized;
        }
        String relative = normalized.substring(1);
        if (relative.contains("..") || relative.contains("\\") || relative.contains("//")) {
            throw new FileNotFoundException("bad path");
        }
        return ASSET_ROOT + relative;
    }

    private byte[] readAsset(String name) throws IOException {
        try (InputStream stream = assets.open(name, AssetManager.ACCESS_STREAMING);
             ByteArrayOutputStream buffer = new ByteArrayOutputStream(64 * 1024)) {
            byte[] chunk = new byte[64 * 1024];
            int read;
            while ((read = stream.read(chunk)) > 0) {
                buffer.write(chunk, 0, read);
            }
            return buffer.toByteArray();
        }
    }

    private void respond(Socket socket, int status, String reason, String mime, byte[] body) throws IOException {
        OutputStream output = socket.getOutputStream();
        String headers = "HTTP/1.1 " + status + " " + reason + "\r\n" +
                "Content-Type: " + mime + "\r\n" +
                "Content-Length: " + body.length + "\r\n" +
                "Cache-Control: no-store\r\n" +
                "X-Content-Type-Options: nosniff\r\n" +
                "Connection: close\r\n\r\n";
        output.write(headers.getBytes("UTF-8"));
        output.write(body);
        output.flush();
    }

    private void respondHeadersOnly(Socket socket, int status, String reason, String mime, int length) throws IOException {
        OutputStream output = socket.getOutputStream();
        String headers = "HTTP/1.1 " + status + " " + reason + "\r\n" +
                "Content-Type: " + mime + "\r\n" +
                "Content-Length: " + length + "\r\n" +
                "Cache-Control: no-store\r\n" +
                "Connection: close\r\n\r\n";
        output.write(headers.getBytes("UTF-8"));
        output.flush();
    }

    private static String readLine(InputStream input) throws IOException {
        StringBuilder builder = new StringBuilder(128);
        int value;
        while ((value = input.read()) >= 0) {
            if (value == '\n') {
                break;
            }
            if (value != '\r') {
                builder.append((char) value);
            }
            if (builder.length() > 8192) {
                break;
            }
        }
        if (value < 0 && builder.length() == 0) {
            return null;
        }
        return builder.toString();
    }

    static String mimeType(String name) {
        String lower = name.toLowerCase(Locale.ROOT);
        if (lower.endsWith(".html") || lower.endsWith(".htm")) return "text/html; charset=utf-8";
        if (lower.endsWith(".css")) return "text/css; charset=utf-8";
        if (lower.endsWith(".js")) return "text/javascript; charset=utf-8";
        if (lower.endsWith(".mjs")) return "text/javascript; charset=utf-8";
        if (lower.endsWith(".json")) return "application/json; charset=utf-8";
        if (lower.endsWith(".webmanifest")) return "application/manifest+json; charset=utf-8";
        if (lower.endsWith(".wasm")) return "application/wasm";
        if (lower.endsWith(".zip")) return "application/zip";
        if (lower.endsWith(".png")) return "image/png";
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
        if (lower.endsWith(".webp")) return "image/webp";
        if (lower.endsWith(".ico")) return "image/x-icon";
        if (lower.endsWith(".wav")) return "audio/wav";
        if (lower.endsWith(".mp3")) return "audio/mpeg";
        if (lower.endsWith(".m4a")) return "audio/mp4";
        if (lower.endsWith(".ogg") || lower.endsWith(".opus")) return "audio/ogg";
        if (lower.endsWith(".py")) return "text/plain; charset=utf-8";
        if (lower.endsWith(".txt") || lower.endsWith(".md")) return "text/plain; charset=utf-8";
        if (lower.endsWith(".map")) return "application/json; charset=utf-8";
        return "application/octet-stream";
    }
}
