package com.weather.feelslike;

import android.app.Activity;
import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Build;
import android.webkit.JavascriptInterface;

import org.json.JSONObject;

/** 仅向本地 WebView 暴露 Widget 缓存同步与系统固定小组件能力。 */
public class QWWidgetBridge {
    private final Activity activity;

    public QWWidgetBridge(Activity activity) {
        this.activity = activity;
    }

    @JavascriptInterface
    public String syncWeather(String json) {
        try {
            if (json == null || json.length() > 32768) return "invalid";
            JSONObject weather = new JSONObject(json);
            if (weather.optString("stationCode", "").trim().isEmpty()
                    || weather.optString("city", "").trim().isEmpty()
                    || !Double.isFinite(weather.optDouble("temperatureC", Double.NaN))
                    || !Double.isFinite(weather.optDouble("feelsLikeC", Double.NaN))) {
                return "invalid";
            }
            long incomingAt = weather.optLong("syncedAt", 0L);
            JSONObject existing = QWWidgetStore.read(activity);
            if (existing != null && existing.optLong("syncedAt", 0L) > incomingAt) {
                // 后台 Worker 的数据更新：仅接收 APP 当前显示偏好，不回写旧天气。
                existing.put("unit", weather.optString("unit", existing.optString("unit", "C")));
                existing.put("lang", weather.optString("lang", existing.optString("lang", "zh-CN")));
                weather = existing;
            } else {
                if (incomingAt <= 0L) weather.put("syncedAt", System.currentTimeMillis());
            }
            if (!QWWidgetStore.write(activity, weather)) return "error";
            QWWidgetProvider.updateAll(activity);
            QWWidgetRefreshWorker.ensureScheduled(activity);
            return "ok";
        } catch (Exception ignored) {
            return "invalid";
        }
    }

    @JavascriptInterface
    public String syncLocation(String city, long locatedAt) {
        if (city == null) return "invalid";
        String value = city.trim();
        if (value.isEmpty() || value.length() > 80) return "invalid";
        long timestamp = locatedAt > 0L ? locatedAt : System.currentTimeMillis();
        if (!QWWidgetStore.writeLocation(activity, value, timestamp)) return "error";
        QWWidgetProvider.updateAll(activity);
        return "ok";
    }

    @JavascriptInterface
    public String addWidget() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            openHome();
            return "manual";
        }
        AppWidgetManager manager = AppWidgetManager.getInstance(activity);
        if (manager == null || !manager.isRequestPinAppWidgetSupported()) {
            openHome();
            return "manual";
        }

        Intent callbackIntent = new Intent(activity, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent callback = PendingIntent.getActivity(
                activity, 1461, callbackIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        ComponentName provider = new ComponentName(activity, QWWidgetProvider.class);
        if (!manager.requestPinAppWidget(provider, null, callback)) {
            openHome();
            return "manual";
        }
        return "requested";
    }

    private void openHome() {
        activity.runOnUiThread(() -> {
            Intent home = new Intent(Intent.ACTION_MAIN)
                    .addCategory(Intent.CATEGORY_HOME)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(home);
        });
    }
}
