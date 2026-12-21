package com.guitartab.studio;

import android.Manifest;
import android.app.ActionBar;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.drawable.ColorDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.Menu;
import android.view.MenuItem;
import android.view.Window;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

/**
 * GuitarTab Studio · 安卓离线版（2.8）。
 *
 * 与 1.0 的局域网客户端不同：APK 自带 Python（Pyodide/WASM）、前端与示例音频，
 * 启动后在本机 127.0.0.1 起一个只读静态服务器，WebView 打开 ?offline=1 页面。
 * 音频解码、起音/音高/TAB/和弦/效果器分析全部在手机本地完成，完全离线。
 */
public class MainActivity extends Activity {

    private static final int REQUEST_FILE_PICKER = 1001;
    private static final int REQUEST_RECORD_AUDIO = 1002;
    private static final int BG = 0xFF0B1220;

    private WebView webView;
    private AssetServer assetServer;
    private ValueCallback<Uri[]> pendingFileCallback;
    private PermissionRequest pendingAudioPermission;
    private boolean errorShown = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Window window = getWindow();
        window.setStatusBarColor(BG);
        window.setNavigationBarColor(BG);
        ActionBar bar = getActionBar();
        if (bar != null) {
            bar.setTitle("GuitarTab Studio · 离线版");
            bar.setBackgroundDrawable(new ColorDrawable(BG));
        }

        try {
            assetServer = new AssetServer(getAssets());
            int port = assetServer.start();
            buildWebView();
            webView.loadUrl("http://127.0.0.1:" + port + "/?offline=1&app=android");
        } catch (Exception error) {
            new AlertDialog.Builder(this)
                    .setTitle("离线引擎启动失败")
                    .setMessage("无法启动内置资源服务：" + error.getMessage())
                    .setPositiveButton("退出", new DialogInterface.OnClickListener() {
                        @Override
                        public void onClick(DialogInterface dialog, int which) {
                            finish();
                        }
                    })
                    .setCancelable(false)
                    .show();
        }
    }

    private void buildWebView() {
        webView = new WebView(this);
        webView.setBackgroundColor(BG);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setMediaPlaybackRequiresUserGesture(true);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setTextZoom(100);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);

        webView.addJavascriptInterface(new LocalBridge(this), "GTSAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                errorShown = false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, android.webkit.WebResourceError error) {
                if (request.isForMainFrame()) {
                    showLoadError();
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (pendingFileCallback != null) {
                    pendingFileCallback.onReceiveValue(null);
                }
                pendingFileCallback = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("audio/*");
                intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[] {
                        "audio/wav", "audio/x-wav", "audio/mpeg", "audio/flac",
                        "audio/mp4", "audio/x-m4a", "audio/ogg", "audio/webm", "audio/*"
                });
                try {
                    startActivityForResult(Intent.createChooser(intent, "选择音频文件"), REQUEST_FILE_PICKER);
                } catch (Exception error) {
                    pendingFileCallback = null;
                    Toast.makeText(MainActivity.this, "没有可用的文件选择器", Toast.LENGTH_LONG).show();
                    return false;
                }
                return true;
            }

            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                if (!containsAudio(request.getResources())) {
                    request.deny();
                    return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(request.getResources());
                    return;
                }
                pendingAudioPermission = request;
                requestPermissions(new String[] { Manifest.permission.RECORD_AUDIO }, REQUEST_RECORD_AUDIO);
            }
        });

        setContentView(webView);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        // singleTask：应用已存在时系统把任务带回前台，这里只同步 Intent，不重建 WebView。
    }

    private static boolean containsAudio(String[] resources) {
        if (resources == null) {
            return false;
        }
        for (String resource : resources) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)) {
                return true;
            }
        }
        return false;
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQUEST_RECORD_AUDIO || pendingAudioPermission == null) {
            return;
        }
        boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (granted) {
            pendingAudioPermission.grant(pendingAudioPermission.getResources());
        } else {
            pendingAudioPermission.deny();
            Toast.makeText(this, "未授权麦克风：仍可上传已有音频文件", Toast.LENGTH_LONG).show();
        }
        pendingAudioPermission = null;
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQUEST_FILE_PICKER) {
            return;
        }
        Uri[] result = null;
        if (resultCode == RESULT_OK && data != null) {
            Uri uri = data.getData();
            if (uri != null) {
                result = new Uri[] { uri };
            } else if (data.getClipData() != null) {
                int count = data.getClipData().getItemCount();
                result = new Uri[count];
                for (int index = 0; index < count; index += 1) {
                    result[index] = data.getClipData().getItemAt(index).getUri();
                }
            }
        }
        if (pendingFileCallback != null) {
            pendingFileCallback.onReceiveValue(result);
            pendingFileCallback = null;
        }
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        menu.add(Menu.NONE, 1, Menu.NONE, "刷新页面");
        menu.add(Menu.NONE, 2, Menu.NONE, "关于离线版");
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == 1) {
            if (webView != null) {
                webView.reload();
            }
            return true;
        }
        if (item.getItemId() == 2) {
            new AlertDialog.Builder(this)
                    .setTitle("GuitarTab Studio 离线版 2.8")
                    .setMessage("完全离线：内置 Python（Pyodide）、numpy 与前端页面，音频分析与 TAB/和弦/效果器计算全部在本机完成，不需要电脑。\n\n首次打开音频时加载离线引擎需要数秒；较长音频的分析耗时取决于手机性能。\n\n支持 wav / mp3 / flac / m4a / ogg / webm；可切换木吉他 / 电吉他模式，六线 TAB 谱与效果器分析可导出 PDF，TXT/JSON/PDF 导出保存到「下载/GuitarTab」。\n\n为避免重复占用内存，同一时间仅运行一个离线实例；再次打开会回到当前页面。")
                    .setPositiveButton("知道了", null)
                    .show();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    private void showLoadError() {
        if (errorShown) {
            return;
        }
        errorShown = true;
        new AlertDialog.Builder(this)
                .setTitle("页面加载失败")
                .setMessage("内置离线页面没有正确启动。请点击「重试」；若仍失败，请重新安装 APK。")
                .setPositiveButton("重试", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        errorShown = false;
                        webView.reload();
                    }
                })
                .setCancelable(true)
                .show();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            if (webView != null && webView.canGoBack()) {
                webView.goBack();
                return true;
            }
            moveTaskToBack(true);
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        if (assetServer != null) {
            assetServer.stop();
            assetServer = null;
        }
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
