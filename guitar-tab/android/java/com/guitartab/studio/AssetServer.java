package com.guitartab.studio;

import android.content.res.AssetManager;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.HttpURLConnection;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.UnknownHostException;
import java.net.URL;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 极简本地静态资源服务器（仅监听 127.0.0.1，随机端口）。
 *
 * APK 内 WebView 通过 http://127.0.0.1:&lt;port&gt;/ 访问 assets/www，
 * 从而获得 secure-context（录音可用）以及正常的 fetch/XHR 同源行为。
 * 静态资源只支持 GET/HEAD，不做目录列表，路径禁止包含 ".."；另提供离线版的
 * 分享文件读取（GET /_shared/&lt;token&gt;）和音频直链下载代理（POST /api/import/url）。
 */
final class AssetServer {

    private static final String ASSET_ROOT = "www/";
    private static final String RECORDING_PREFIX = "/_recording/";
    private static final String SHARED_PREFIX = "/_shared/";
    private static final String IMPORT_PATH = "/api/import/url";
    private static final String IMPORT_POLICY = "direct-audio-only";
    private static final int WORKERS = 4;
    private static final int MAX_IMPORT_BYTES = 64 * 1024 * 1024;
    private static final int MAX_IMPORT_REQUEST_BYTES = 64 * 1024;
    private static final Pattern URL_PATTERN = Pattern.compile(
            "https?://[A-Za-z0-9\\-._~:/?#\\[\\]@!$&()*+,;=%]+", Pattern.CASE_INSENSITIVE);
    private static final Pattern FILENAME_STAR = Pattern.compile("filename\\*\\s*=\\s*([^;]+)", Pattern.CASE_INSENSITIVE);
    private static final Pattern FILENAME_PLAIN = Pattern.compile("filename\\s*=\\s*(?:\"([^\"]*)\"|([^;\\s]+))", Pattern.CASE_INSENSITIVE);
    private static final String[] BLOCKED_PLATFORM_HOSTS = new String[] {
            "youtube.com", "youtu.be", "bilibili.com", "b23.tv", "bili2233.cn",
            "music.163.com", "163cn.tv", "music.qq.com", "y.qq.com", "i.y.qq.com",
            "c.y.qq.com", "c6.y.qq.com", "kg.qq.com", "kugou.com", "kuwo.cn",
            "music.migu.cn", "m.migu.cn", "douyin.com", "iesdouyin.com", "tiktok.com",
            "kuaishou.com", "v.kuaishou.com", "spotify.com", "soundcloud.com",
            "music.apple.com", "podcasts.apple.com", "ximalaya.com", "lizhi.fm",
            "qingting.fm", "changba.com"
    };
    private static final Map<String, String> EXT_TO_MIME = new HashMap<>();
    private static final Map<String, String> MIME_TO_EXT = new HashMap<>();

    static {
        registerMime("wav", "audio/wav");
        registerMime("mp3", "audio/mpeg");
        registerMime("flac", "audio/flac");
        registerMime("m4a", "audio/mp4");
        registerMime("m4b", "audio/mp4");
        registerMime("ogg", "audio/ogg");
        registerMime("oga", "audio/ogg");
        registerMime("opus", "audio/ogg");
        registerMime("webm", "audio/webm");
        registerMime("aac", "audio/aac");
        registerMime("3gp", "audio/3gpp");
        registerMime("mp4", "audio/mp4");
    }

    private final AssetManager assets;
    private ServerSocket serverSocket;
    private ExecutorService pool;
    private volatile boolean running;
    private volatile String activeRecordingToken;
    private volatile File activeRecordingFile;
    private volatile String activeSharedToken;
    private volatile File activeSharedFile;
    private volatile String activeSharedMime;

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

    void setSharedFile(String token, File file, String mime) {
        this.activeSharedToken = token;
        this.activeSharedFile = file;
        this.activeSharedMime = mime;
    }

    void clearShared() {
        this.activeSharedToken = null;
        this.activeSharedFile = null;
        this.activeSharedMime = null;
    }

    private static void registerMime(String ext, String mime) {
        EXT_TO_MIME.put(ext, mime);
        if (!MIME_TO_EXT.containsKey(mime)) {
            MIME_TO_EXT.put(mime, ext);
        }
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
            // 本服务器固定 Connection: close；把请求头收集起来供导入代理判断 Content-Length / Content-Type。
            Map<String, String> headers = new LinkedHashMap<>();
            String line;
            do {
                line = readLine(input);
                if (line != null && !line.isEmpty()) {
                    int colon = line.indexOf(':');
                    if (colon > 0) {
                        headers.put(line.substring(0, colon).trim().toLowerCase(Locale.ROOT),
                                line.substring(colon + 1).trim());
                    }
                }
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
            if (IMPORT_PATH.equals(path)) {
                if (!"POST".equals(method)) {
                    respondJsonError(socket, 405, "METHOD_NOT_ALLOWED", "请使用 POST 导入音频链接");
                    return;
                }
                handleImportUrl(socket, input, headers);
                return;
            }
            if (!"GET".equals(method) && !"HEAD".equals(method)) {
                respondJsonError(socket, 405, "METHOD_NOT_ALLOWED", "Method Not Allowed");
                return;
            }
            if (path.startsWith(RECORDING_PREFIX)) {
                serveRecording(socket, method, path);
                return;
            }
            if (path.startsWith(SHARED_PREFIX)) {
                serveShared(socket, method, path);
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

    private void serveShared(Socket socket, String method, String path) throws IOException {
        String token = activeSharedToken;
        File file = activeSharedFile;
        String expected = token == null ? null : SHARED_PREFIX + token;
        if (expected == null || !expected.equals(path) || file == null || !file.isFile()) {
            respond(socket, 404, "Not Found", "text/plain; charset=utf-8", "Not Found".getBytes("UTF-8"));
            return;
        }
        String mime = activeSharedMime == null ? mimeType(file.getName()) : activeSharedMime;
        if ("HEAD".equals(method)) {
            respondHeadersOnly(socket, 200, "OK", mime, (int) Math.min(Integer.MAX_VALUE, file.length()));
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
        respond(socket, 200, "OK", mime, body);
    }

    private void handleImportUrl(Socket socket, InputStream input, Map<String, String> headers) throws IOException {
        try {
            String contentType = valueOrEmpty(headers.get("content-type")).toLowerCase(Locale.ROOT);
            if (!contentType.startsWith("application/json")) {
                respondJsonError(socket, 415, "UNSUPPORTED_MEDIA_TYPE", "请求体必须是 JSON");
                return;
            }
            int length;
            try {
                length = Integer.parseInt(valueOrEmpty(headers.get("content-length")).trim());
            } catch (NumberFormatException error) {
                length = -1;
            }
            if (length > MAX_IMPORT_REQUEST_BYTES) {
                respondJsonError(socket, 413, "REQUEST_TOO_LARGE", "请求体过大");
                return;
            }
            if (length <= 0) {
                respondJsonError(socket, 400, "INVALID_PARAM", "请提供音频链接（请求体不能为空）");
                return;
            }
            byte[] requestBody = readExact(input, length);
            JSONObject payload;
            try {
                payload = new JSONObject(new String(requestBody, "UTF-8"));
            } catch (JSONException error) {
                respondJsonError(socket, 400, "INVALID_PARAM", "请求体不是有效的 JSON");
                return;
            }
            String rawUrl = payload.optString("url", "").trim();
            Matcher matcher = URL_PATTERN.matcher(rawUrl);
            if (!matcher.find()) {
                respondJsonError(socket, 400, "INVALID_PARAM", "没有找到可导入的 http/https 音频链接");
                return;
            }
            String url = trimUrlTail(matcher.group());
            if (url.isEmpty()) {
                respondJsonError(socket, 400, "INVALID_PARAM", "没有找到可导入的 http/https 音频链接");
                return;
            }
            DownloadedAudio audio = downloadAudio(url);
            String encodedName = URLEncoder.encode(audio.filename, "UTF-8").replace("+", "%20");
            String asciiName = asciiFilename(audio.filename);
            String extraHeaders = "Content-Disposition: attachment; filename=\"" + asciiName + "\"; filename*=UTF-8''" + encodedName + "\r\n" +
                    "X-GuitarTab-Filename: " + encodedName + "\r\n" +
                    "X-GuitarTab-Import-Policy: " + IMPORT_POLICY + "\r\n";
            respond(socket, 200, "OK", audio.mime, audio.bytes, extraHeaders);
        } catch (IOException error) {
            String message = error.getMessage();
            respondJsonError(socket, 400, "IMPORT_FAILED", message == null || message.trim().isEmpty() ? "音频下载失败" : message);
        } catch (Exception error) {
            String message = error.getMessage();
            respondJsonError(socket, 400, "IMPORT_FAILED", "音频下载失败" + (message == null || message.trim().isEmpty() ? "" : "：" + message));
        }
    }

    private static final class DownloadedAudio {
        final String filename;
        final String mime;
        final byte[] bytes;

        DownloadedAudio(String filename, String mime, byte[] bytes) {
            this.filename = filename;
            this.mime = mime;
            this.bytes = bytes;
        }
    }

    private DownloadedAudio downloadAudio(String rawUrl) throws IOException {
        String current = rawUrl;
        int redirects = 0;
        while (true) {
            URL url = new URL(current);
            String protocol = url.getProtocol().toLowerCase(Locale.ROOT);
            if (!"http".equals(protocol) && !"https".equals(protocol)) {
                throw new IOException("仅支持 http/https 音频链接");
            }
            validateImportUrl(url);
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) url.openConnection();
                connection.setInstanceFollowRedirects(false);
                connection.setConnectTimeout(15000);
                connection.setReadTimeout(30000);
                connection.setRequestMethod("GET");
                connection.setRequestProperty("User-Agent", "GuitarTabStudio/3.2 (audio direct-link import; no platform scraping)");
                connection.setRequestProperty("Accept", "audio/*,application/ogg;q=0.9,video/*;q=0.5,application/octet-stream;q=0.4,*/*;q=0.1");
                int status = connection.getResponseCode();
                if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                    String location = connection.getHeaderField("Location");
                    if (location == null || location.trim().isEmpty()) {
                        throw new IOException("远程服务器重定向缺少目标地址");
                    }
                    redirects += 1;
                    if (redirects > 5) {
                        throw new IOException("链接重定向次数过多");
                    }
                    current = new URL(url, location.trim()).toString();
                    continue;
                }
                if (status != 200) {
                    throw new IOException("远程服务器返回 HTTP " + status + "，无法下载音频");
                }
                String mime = baseMime(connection.getContentType());
                if (mime.isEmpty()) {
                    mime = "application/octet-stream";
                }
                if (mime.startsWith("text/") || mime.equals("application/json") || mime.endsWith("+json")
                        || mime.equals("application/xml") || mime.endsWith("+xml") || mime.contains("html")) {
                    throw new IOException("该链接返回的是网页/文本而不是音频文件。仅支持公网音频直链；出于版权与平台规则，不解析音乐平台分享页，请导入你有权使用的音频文件或直链");
                }
                String mimeExt = extFromMime(mime);
                String name = filenameFromDisposition(connection.getHeaderField("Content-Disposition"));
                if (name.isEmpty()) {
                    name = filenameFromUrl(url);
                }
                String ext = extensionOf(name);
                if (!ext.isEmpty() && !SUPPORTED_ANDROID_EXT.contains(ext)) {
                    if (!mimeExt.isEmpty()) {
                        name = stripExtension(name) + "." + mimeExt;
                        ext = mimeExt;
                    }
                }
                if (ext.isEmpty()) {
                    if (!mimeExt.isEmpty()) {
                        name = (name.isEmpty() ? "imported-audio" : name) + "." + mimeExt;
                        ext = mimeExt;
                    }
                }
                if (name.isEmpty()) {
                    name = "imported-audio" + (ext.isEmpty() ? "" : "." + ext);
                }
                if (ext.isEmpty() || !SUPPORTED_ANDROID_EXT.contains(ext)) {
                    throw new IOException("不支持的音频格式" + (ext.isEmpty() ? "（" + mime + "）" : "（." + ext + "）")
                            + "：请使用 wav / mp3 / flac / m4a / ogg / opus / webm / aac 等音频");
                }
                if (!mime.startsWith("audio/") && !mime.startsWith("video/") && !mime.equals("application/octet-stream")) {
                    throw new IOException("该链接返回的不是音频（" + mime + "）");
                }
                int contentLength = connection.getContentLength();
                if (contentLength > MAX_IMPORT_BYTES) {
                    throw new IOException("音频超过 64 MB 上限");
                }
                ByteArrayOutputStream buffer = new ByteArrayOutputStream(contentLength > 0 ? Math.min(contentLength, 1024 * 1024) : 64 * 1024);
                long total = 0;
                byte[] chunk = new byte[64 * 1024];
                try (InputStream stream = connection.getInputStream()) {
                    int read;
                    while ((read = stream.read(chunk)) > 0) {
                        total += read;
                        if (total > MAX_IMPORT_BYTES) {
                            throw new IOException("音频超过 64 MB 上限");
                        }
                        buffer.write(chunk, 0, read);
                    }
                }
                if (total == 0) {
                    throw new IOException("下载的音频为空");
                }
                byte[] downloaded = buffer.toByteArray();
                if (looksLikeMarkup(downloaded)) {
                    throw new IOException("该链接返回的是网页而不是音频文件。仅支持公网音频直链，不解析平台分享页");
                }
                name = sanitizeDownloadName(name);
                return new DownloadedAudio(name, mime, downloaded);
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
        }
    }

    private static final java.util.Set<String> SUPPORTED_ANDROID_EXT = new java.util.HashSet<>(java.util.Arrays.asList(
            "wav", "mp3", "flac", "m4a", "m4b", "ogg", "oga", "opus", "webm", "aac", "3gp", "mp4"));

    private static void validateImportUrl(URL url) throws IOException {
        if (url == null) {
            throw new IOException("链接格式无效");
        }
        if (url.getUserInfo() != null && !url.getUserInfo().isEmpty()) {
            throw new IOException("链接不能包含用户名或密码等登录凭据");
        }
        String host = url.getHost();
        if (host == null || host.trim().isEmpty()) {
            throw new IOException("链接缺少服务器域名");
        }
        String normalized = host.trim().toLowerCase(Locale.ROOT);
        while (normalized.endsWith(".")) {
            normalized = normalized.substring(0, normalized.length() - 1);
        }
        if (normalized.isEmpty()) {
            throw new IOException("链接缺少服务器域名");
        }
        for (String blocked : BLOCKED_PLATFORM_HOSTS) {
            if (normalized.equals(blocked) || normalized.endsWith("." + blocked)) {
                throw new IOException("出于版权与平台规则，本软件不解析音乐/视频平台分享页。请使用平台官方导出/下载功能（仅限你有权使用的内容），或导入本地音频文件 / 你有权使用的音频直链");
            }
        }
        InetAddress[] addresses;
        try {
            addresses = InetAddress.getAllByName(host);
        } catch (UnknownHostException error) {
            throw new IOException("下载失败：无法解析服务器域名（" + host + "）");
        }
        if (addresses == null || addresses.length == 0) {
            throw new IOException("下载失败：无法解析服务器域名（" + host + "）");
        }
        for (InetAddress address : addresses) {
            if (!isPublicAddress(address)) {
                throw new IOException("仅支持公网音频直链：不允许访问本机、局域网或保留地址");
            }
        }
    }

    private static boolean isPublicAddress(InetAddress address) {
        if (address == null) {
            return false;
        }
        byte[] bytes = address.getAddress();
        if (bytes == null) {
            return false;
        }
        // IPv4-mapped IPv6（::ffff:a.b.c.d）按 IPv4 检查，避免绕过内网限制。
        if (bytes.length == 16) {
            boolean mapped = true;
            for (int i = 0; i < 10; i++) {
                if (bytes[i] != 0) {
                    mapped = false;
                    break;
                }
            }
            if (mapped && (bytes[10] & 0xff) == 0xff && (bytes[11] & 0xff) == 0xff) {
                byte[] v4 = new byte[] { bytes[12], bytes[13], bytes[14], bytes[15] };
                try {
                    return isPublicAddress(InetAddress.getByAddress(v4));
                } catch (UnknownHostException error) {
                    return false;
                }
            }
        }
        if (address.isAnyLocalAddress() || address.isLoopbackAddress() || address.isLinkLocalAddress()
                || address.isSiteLocalAddress() || address.isMulticastAddress()) {
            return false;
        }
        if (bytes.length == 4) {
            int a = bytes[0] & 0xff;
            int b = bytes[1] & 0xff;
            int c = bytes[2] & 0xff;
            if (a == 0 || a == 10 || a == 127) return false;
            if (a == 100 && b >= 64 && b <= 127) return false; // CGNAT 100.64.0.0/10
            if (a == 169 && b == 254) return false;
            if (a == 172 && b >= 16 && b <= 31) return false;
            if (a == 192 && b == 0 && c == 0) return false;
            if (a == 192 && b == 0 && c == 2) return false;
            if (a == 192 && b == 168) return false;
            if (a == 198 && (b == 18 || b == 19)) return false;
            if (a == 198 && b == 51 && c == 100) return false;
            if (a == 203 && b == 0 && c == 113) return false;
            if (a >= 224) return false; // 组播与保留/广播地址
            return true;
        }
        if (bytes.length == 16) {
            int first = bytes[0] & 0xff;
            if ((first & 0xfe) == 0xfc) return false; // ULA fc00::/7
            if (first == 0xfe && (bytes[1] & 0xc0) == 0x80) return false; // link-local
            if (first == 0xfe && (bytes[1] & 0xc0) == 0xc0) return false; // site-local
            if (first == 0xff) return false; // multicast
            if (first == 0x00 && (bytes[1] & 0xff) == 0x64 && (bytes[2] & 0xff) == 0xff && (bytes[3] & 0xff) == 0x9b) {
                byte[] v4 = new byte[] { bytes[12], bytes[13], bytes[14], bytes[15] };
                try {
                    return isPublicAddress(InetAddress.getByAddress(v4));
                } catch (UnknownHostException error) {
                    return false;
                }
            }
            return true;
        }
        return false;
    }

    private static boolean looksLikeMarkup(byte[] data) {
        if (data == null || data.length == 0) {
            return false;
        }
        int length = Math.min(data.length, 512);
        String sample = new String(data, 0, length, java.nio.charset.StandardCharsets.UTF_8)
                .trim().toLowerCase(Locale.ROOT);
        return sample.startsWith("<!doctype html") || sample.startsWith("<html")
                || sample.startsWith("<script") || sample.startsWith("<?xml")
                || sample.substring(0, Math.min(sample.length(), 200)).contains("<html");
    }

    private static byte[] readExact(InputStream input, int length) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream(length);
        byte[] chunk = new byte[8192];
        int remaining = length;
        while (remaining > 0) {
            int read = input.read(chunk, 0, Math.min(chunk.length, remaining));
            if (read < 0) {
                throw new IOException("请求体不完整");
            }
            buffer.write(chunk, 0, read);
            remaining -= read;
        }
        return buffer.toByteArray();
    }

    private static String valueOrEmpty(String value) {
        return value == null ? "" : value;
    }

    private static String trimUrlTail(String url) {
        String cleaned = url.trim();
        while (cleaned.length() > 0 && ".,;!?)]}'\"".indexOf(cleaned.charAt(cleaned.length() - 1)) >= 0) {
            cleaned = cleaned.substring(0, cleaned.length() - 1);
        }
        return cleaned;
    }

    private static String baseMime(String contentType) {
        if (contentType == null) {
            return "";
        }
        int semicolon = contentType.indexOf(';');
        String value = semicolon >= 0 ? contentType.substring(0, semicolon) : contentType;
        return value.trim().toLowerCase(Locale.ROOT);
    }

    private static String extFromMime(String mime) {
        String ext = MIME_TO_EXT.get(baseMime(mime));
        return ext == null ? "" : ext;
    }

    private static String extensionOf(String name) {
        if (name == null) {
            return "";
        }
        int dot = name.lastIndexOf('.');
        if (dot < 0 || dot == name.length() - 1) {
            return "";
        }
        return name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    private static String stripExtension(String name) {
        int dot = name.lastIndexOf('.');
        return dot > 0 ? name.substring(0, dot) : name;
    }

    private static String sanitizeDownloadName(String raw) {
        String name = raw == null ? "" : raw.trim();
        name = name.replaceAll("[\\x00-\\x1f\\x7f\\\\/:*?\"<>|]+", "_").trim();
        while (name.startsWith(".")) {
            name = name.substring(1);
        }
        if (name.isEmpty()) {
            name = "imported-audio";
        }
        if (name.length() > 120) {
            String ext = extensionOf(name);
            int baseLimit = ext.isEmpty() ? 120 : 119 - ext.length();
            String base = stripExtension(name);
            if (base.length() > baseLimit) {
                base = base.substring(0, baseLimit);
            }
            name = base + (ext.isEmpty() ? "" : "." + ext);
        }
        return name;
    }

    private static String asciiFilename(String name) {
        String ascii = name.replaceAll("[^A-Za-z0-9._-]", "_");
        return ascii.isEmpty() ? "imported-audio" : ascii;
    }

    private static String decodeUrlText(String value) {
        try {
            return URLDecoder.decode(value.replace("+", "%2B"), "UTF-8");
        } catch (Exception error) {
            return value;
        }
    }

    private static String filenameFromDisposition(String disposition) {
        if (disposition == null || disposition.trim().isEmpty()) {
            return "";
        }
        Matcher star = FILENAME_STAR.matcher(disposition);
        if (star.find()) {
            String value = star.group(1).trim();
            while (value.startsWith("\"") || value.endsWith("\"")) {
                if (value.startsWith("\"")) value = value.substring(1);
                if (value.endsWith("\"")) value = value.substring(0, value.length() - 1);
            }
            int marker = value.indexOf("''");
            if (marker >= 0) {
                value = value.substring(marker + 2);
            } else {
                int firstQuote = value.indexOf('\'');
                int secondQuote = firstQuote >= 0 ? value.indexOf('\'', firstQuote + 1) : -1;
                if (secondQuote > firstQuote) {
                    value = value.substring(secondQuote + 1);
                }
            }
            String decoded = decodeUrlText(value);
            if (!decoded.isEmpty()) {
                return decoded;
            }
        }
        Matcher plain = FILENAME_PLAIN.matcher(disposition);
        if (plain.find()) {
            String value = plain.group(1) != null ? plain.group(1) : plain.group(2);
            if (value != null) {
                value = decodeUrlText(value.trim());
                if (!value.isEmpty()) {
                    return value;
                }
            }
        }
        return "";
    }

    private static String filenameFromUrl(URL url) {
        String path = url.getPath();
        if (path == null) {
            return "";
        }
        int slash = path.lastIndexOf('/');
        String segment = slash >= 0 ? path.substring(slash + 1) : path;
        return segment.isEmpty() ? "" : decodeUrlText(segment);
    }

    private void respondJsonError(Socket socket, int status, String code, String message) throws IOException {
        String json = "{\"ok\":false,\"error\":{\"code\":" + JSONObject.quote(code) + ",\"message\":" + JSONObject.quote(message) + "}}";
        String reason;
        if (status == 400) reason = "Bad Request";
        else if (status == 405) reason = "Method Not Allowed";
        else if (status == 413) reason = "Payload Too Large";
        else if (status == 415) reason = "Unsupported Media Type";
        else reason = "Error";
        respond(socket, status, reason, "application/json; charset=utf-8", json.getBytes("UTF-8"));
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
        respond(socket, status, reason, mime, body, null);
    }

    private void respond(Socket socket, int status, String reason, String mime, byte[] body, String extraHeaders) throws IOException {
        OutputStream output = socket.getOutputStream();
        String headers = "HTTP/1.1 " + status + " " + reason + "\r\n" +
                "Content-Type: " + mime + "\r\n" +
                "Content-Length: " + body.length + "\r\n" +
                "Cache-Control: no-store\r\n" +
                "X-Content-Type-Options: nosniff\r\n" +
                "Connection: close\r\n" +
                (extraHeaders == null ? "" : extraHeaders) +
                "\r\n";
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
        if (lower.endsWith(".flac")) return "audio/flac";
        if (lower.endsWith(".m4a")) return "audio/mp4";
        if (lower.endsWith(".m4b")) return "audio/mp4";
        if (lower.endsWith(".oga") || lower.endsWith(".ogg") || lower.endsWith(".opus")) return "audio/ogg";
        if (lower.endsWith(".webm")) return "audio/webm";
        if (lower.endsWith(".aac")) return "audio/aac";
        if (lower.endsWith(".3gp")) return "audio/3gpp";
        if (lower.endsWith(".mp4")) return "audio/mp4";
        if (lower.endsWith(".py")) return "text/plain; charset=utf-8";
        if (lower.endsWith(".txt") || lower.endsWith(".md")) return "text/plain; charset=utf-8";
        if (lower.endsWith(".map")) return "application/json; charset=utf-8";
        return "application/octet-stream";
    }
}
