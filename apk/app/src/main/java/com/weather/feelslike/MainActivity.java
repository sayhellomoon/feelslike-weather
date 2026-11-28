package com.weather.feelslike;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.view.Display;
import android.view.WindowManager;
import android.webkit.GeolocationPermissions;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

public class MainActivity extends Activity {
    private static final int REQ_LOC = 1;
    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        WebView.setWebContentsDebuggingEnabled(true); // 真机 CDP 调试用
        web = new WebView(this);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        // 资产页以 file:// 打开，放行其跨源请求中央气象台接口
        s.setAllowUniversalAccessFromFileURLs(true);
        s.setMediaPlaybackRequiresUserGesture(false);

        // 桌面小组件专用桥：只暴露天气缓存同步与系统添加入口
        web.addJavascriptInterface(new QWWidgetBridge(this), "QiWenWidgetNative");

        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback cb) {
                cb.invoke(origin, true, false);
            }
        });

        requestLocationPermissionIfNeeded();
        applyMaxRefreshRate(); // 尽量早于 setContentView，部分 ROM 只认窗口首次属性

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState);
        } else {
            web.loadUrl("file:///android_asset/index.html");
        }
        setContentView(web);
    }

    /**
     * 高刷屏适配：请求当前物理分辨率下刷新率最高的显示模式并锁定，
     * 使 WebView 的合成与选项卡过渡动画全程跑在 120Hz 及更高刷新率上，
     * 避免部分机型默认 60Hz、动画途中刷新率回落导致的掉帧。
     */
    private void applyMaxRefreshRate() {
        Display display;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            display = getDisplay();
        } else {
            display = ((WindowManager) getSystemService(WINDOW_SERVICE)).getDefaultDisplay();
        }
        if (display == null) return;

        Display.Mode[] modes = display.getSupportedModes();
        if (modes == null || modes.length == 0) return;
        Display.Mode current = display.getMode();

        // 优先在与当前物理分辨率相同的模式中选最高刷新率（避免切到低分辨率高刷模式）
        Display.Mode best = current;
        for (Display.Mode m : modes) {
            if (m.getPhysicalWidth() == current.getPhysicalWidth()
                    && m.getPhysicalHeight() == current.getPhysicalHeight()
                    && m.getRefreshRate() > best.getRefreshRate()) {
                best = m;
            }
        }

        WindowManager.LayoutParams lp = getWindow().getAttributes();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                // 标准做法 + 兼容部分只看 preferredRefreshRate 的国产 ROM：两个字段同时给
                lp.preferredDisplayModeId = best.getModeId();
                lp.preferredRefreshRate = best.getRefreshRate();
            } else {
                lp.preferredRefreshRate = best.getRefreshRate();
            }
            getWindow().setAttributes(lp);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 用户可能在系统设置切换过刷新率（如 60/120Hz 自适应），回前台时重新锁定
        applyMaxRefreshRate();
        // 前台恢复时主动把 JS 缓存的最新实况推送到 Widget 原生持久缓存
        if (web != null) {
            web.evaluateJavascript(
                    "window.QiWenWidget&&window.QiWenWidget.syncCached&&window.QiWenWidget.syncCached()",
                    null);
        }
    }

    private void requestLocationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT < 23) return;
        String[] ps = { Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION };
        boolean anyGranted = false;
        for (String p : ps) {
            if (checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED) { anyGranted = true; break; }
        }
        if (!anyGranted) requestPermissions(ps, REQ_LOC);
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        web.saveState(outState);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
