package com.weather.feelslike;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

/** 桌面小组件专用的持久缓存，独立于 WebView 设置存储。 */
final class QWWidgetStore {
    private static final String PREFS = "qiwen_widget";
    private static final String WEATHER = "weather";
    private static final String LOCATION_PREFS = "qiwen_widget_location";
    private static final String LOCATION_CITY = "city";
    private static final String LOCATION_AT = "locatedAt";

    private QWWidgetStore() {}

    static JSONObject read(Context context) {
        SharedPreferences prefs = context.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String raw = prefs.getString(WEATHER, "");
        if (raw == null || raw.isEmpty()) return null;
        try {
            return new JSONObject(raw);
        } catch (Exception ignored) {
            return null;
        }
    }

    static boolean write(Context context, JSONObject weather) {
        return context.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putString(WEATHER, weather.toString())
                .commit();
    }

    static boolean writeLocation(Context context, String city, long locatedAt) {
        return context.getApplicationContext()
                .getSharedPreferences(LOCATION_PREFS, Context.MODE_PRIVATE)
                .edit()
                .putString(LOCATION_CITY, city)
                .putLong(LOCATION_AT, locatedAt)
                .commit();
    }

    static String readLocationCity(Context context) {
        return context.getApplicationContext()
                .getSharedPreferences(LOCATION_PREFS, Context.MODE_PRIVATE)
                .getString(LOCATION_CITY, "");
    }

    static long readLocationAt(Context context) {
        return context.getApplicationContext()
                .getSharedPreferences(LOCATION_PREFS, Context.MODE_PRIVATE)
                .getLong(LOCATION_AT, 0L);
    }
}
