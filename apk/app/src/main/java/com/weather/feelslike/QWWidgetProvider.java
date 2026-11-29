package com.weather.feelslike;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.widget.RemoteViews;

import org.json.JSONObject;

import java.util.Locale;

/** 2×1 优先、可横向扩展至 4×1 的天气桌面小组件。 */
public class QWWidgetProvider extends AppWidgetProvider {

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] appWidgetIds) {
        QWWidgetRefreshWorker.ensureScheduled(context);
        for (int id : appWidgetIds) render(context, manager, id);
    }

    @Override
    public void onEnabled(Context context) {
        QWWidgetRefreshWorker.ensureScheduled(context);
    }

    @Override
    public void onDisabled(Context context) {
        QWWidgetRefreshWorker.cancel(context);
    }

    @Override
    public void onAppWidgetOptionsChanged(Context context, AppWidgetManager manager,
                                          int appWidgetId, Bundle newOptions) {
        render(context, manager, appWidgetId);
    }

    static boolean hasWidgets(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        return manager != null && manager.getAppWidgetIds(component(context)).length > 0;
    }

    static void updateAll(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        if (manager == null) return;
        int[] ids = manager.getAppWidgetIds(component(context));
        for (int id : ids) render(context, manager, id);
    }

    private static ComponentName component(Context context) {
        return new ComponentName(context, QWWidgetProvider.class);
    }

    private static void render(Context context, AppWidgetManager manager, int appWidgetId) {
        RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.qw_widget);
        JSONObject weather = QWWidgetStore.read(context);
        String locationCity = QWWidgetStore.readLocationCity(context);
        long locationAt = QWWidgetStore.readLocationAt(context);
        String lang = weather != null ? weather.optString("lang", "zh-CN")
                : ("zh".equals(Locale.getDefault().getLanguage()) ? "zh-CN" : "en-US");
        if (weather == null) {
            views.setTextViewText(R.id.qw_city, locationCity.isEmpty() ? "Qi温" : locationCity);
            views.setTextViewText(R.id.qw_summary, context.getString(R.string.qw_widget_waiting));
            views.setTextViewText(R.id.qw_temperature, "--");
            views.setTextViewText(R.id.qw_feels, "");
        } else {
            String unit = weather.optString("unit", "C");
            views.setTextViewText(R.id.qw_city,
                    locationCity.isEmpty() ? weather.optString("city", "Qi温") : locationCity);
            views.setTextViewText(R.id.qw_summary, weather.optString("summary", ""));
            views.setTextViewText(R.id.qw_temperature,
                    formatTemp(weather.optDouble("temperatureC", Double.NaN), unit));
            String label = "en-US".equals(lang) ? "Feels " : "体感 ";
            views.setTextViewText(R.id.qw_feels,
                    label + formatTemp(weather.optDouble("feelsLikeC", Double.NaN), unit));
        }
        if (locationAt > 0L) {
            long elapsed = Math.max(0L, System.currentTimeMillis() - locationAt);
            views.setTextViewText(R.id.qw_location_time, formatLocationTime(elapsed, lang));
            views.setTextColor(R.id.qw_location_time, Color.parseColor(
                    elapsed >= 12L * 60L * 60L * 1000L ? "#ADB5B3" : "#55706C"));
        } else {
            views.setTextViewText(R.id.qw_location_time, "");
        }

        Intent openApp = new Intent(context, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pendingIntent = PendingIntent.getActivity(
                context, 1460, openApp,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        views.setOnClickPendingIntent(R.id.qw_widget_root, pendingIntent);
        manager.updateAppWidget(appWidgetId, views);
    }

    private static String formatLocationTime(long elapsedMs, String lang) {
        long minutes = elapsedMs / 60000L;
        return "en-US".equals(lang)
                ? String.format(Locale.US, "Last located: %d min ago", minutes)
                : String.format(Locale.CHINA, "上次定位：%d分钟前", minutes);
    }

    private static String formatTemp(double celsius, String unit) {
        if (Double.isNaN(celsius) || Double.isInfinite(celsius)) return "--";
        boolean fahrenheit = "F".equals(unit);
        double value = fahrenheit ? celsius * 9.0 / 5.0 + 32.0 : celsius;
        return String.format(Locale.US, "%.1f°%s", value, fahrenheit ? "F" : "C");
    }
}
