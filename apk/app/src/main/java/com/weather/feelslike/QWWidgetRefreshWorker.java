package com.weather.feelslike;

import android.content.Context;

import androidx.work.Constraints;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

/** 每 30 分钟按 APP 缓存的城市站刷新；失败时保留并渲染上次缓存。 */
public class QWWidgetRefreshWorker extends Worker {
    private static final String WORK_NAME = "qiwen_widget_weather_30m";

    public QWWidgetRefreshWorker(Context context, WorkerParameters params) {
        super(context, params);
    }

    static void ensureScheduled(Context context) {
        if (!QWWidgetProvider.hasWidgets(context)) return;
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        PeriodicWorkRequest request = new PeriodicWorkRequest.Builder(
                QWWidgetRefreshWorker.class, 30, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build();
        WorkManager.getInstance(context.getApplicationContext()).enqueueUniquePeriodicWork(
                WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, request);
    }

    static void cancel(Context context) {
        WorkManager.getInstance(context.getApplicationContext()).cancelUniqueWork(WORK_NAME);
    }

    @Override
    public Result doWork() {
        Context context = getApplicationContext();
        JSONObject cached = QWWidgetStore.read(context);
        if (cached == null) {
            QWWidgetProvider.updateAll(context);
            return Result.success();
        }

        String stationCode = cached.optString("stationCode", "").trim();
        if (stationCode.isEmpty()) {
            QWWidgetProvider.updateAll(context);
            return Result.success();
        }

        try {
            JSONObject real = fetchReal(stationCode);
            JSONObject latest = QWWidgetStore.read(context);
            // 请求期间 APP 若已切换城市，丢弃旧站结果，避免覆盖新缓存。
            if (latest == null || !stationCode.equals(latest.optString("stationCode"))) {
                return Result.success();
            }

            JSONObject weather = real.getJSONObject("weather");
            JSONObject wind = real.getJSONObject("wind");
            double temperatureC = weather.getDouble("temperature");
            double humidity = weather.optDouble("humidity", 70.0);
            double windMs = wind.optDouble("speed", 0.0);
            double windKmh = Math.round(windMs * 3.6 * 10.0) / 10.0;
            double humidityCorrection = temperatureC > 17.0
                    ? (humidity - 70.0) / 15.0
                    : -(humidity - 70.0) / 15.0;
            double feelsLikeC = temperatureC + humidityCorrection - (windKmh / 3.6 - 2.0) / 2.0;
            String summary = weather.optString("info", "");
            if ("9999".equals(summary)) summary = "";

            latest.put("temperatureC", temperatureC);
            latest.put("feelsLikeC", feelsLikeC);
            latest.put("summary", summary);
            latest.put("publishTime", real.optString("publish_time", ""));
            latest.put("syncedAt", System.currentTimeMillis());
            QWWidgetStore.write(context, latest);
        } catch (Exception ignored) {
            // 网络或接口失败不清理缓存，下一次周期任务再试。
        }
        QWWidgetProvider.updateAll(context);
        return Result.success();
    }

    private static JSONObject fetchReal(String stationCode) throws Exception {
        String url = "https://www.nmc.cn/rest/weather?stationid="
                + URLEncoder.encode(stationCode, "UTF-8");
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        try {
            connection.setRequestMethod("GET");
            connection.setConnectTimeout(9000);
            connection.setReadTimeout(9000);
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("User-Agent", "QiWen-Widget/1.4.7 Android");
            if (connection.getResponseCode() != HttpURLConnection.HTTP_OK) {
                throw new IllegalStateException("NMC HTTP " + connection.getResponseCode());
            }
            String body = readLimited(connection.getInputStream(), 1024 * 1024);
            JSONObject real = new JSONObject(body).getJSONObject("data").getJSONObject("real");
            if (!real.has("weather") || !real.getJSONObject("weather").has("temperature")) {
                throw new IllegalStateException("NMC observation unavailable");
            }
            return real;
        } finally {
            connection.disconnect();
        }
    }

    private static String readLimited(InputStream input, int limit) throws Exception {
        try (InputStream stream = input; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int total = 0;
            int count;
            while ((count = stream.read(buffer)) != -1) {
                total += count;
                if (total > limit) throw new IllegalStateException("NMC response too large");
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }
}
