package io.github.idrismohd2170.tbstream;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Parcelable;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** A WebView for the UI, plus the few things a page cannot do: call TorBox and start mpv. */
public class MainActivity extends Activity {
    private static final String API = "https://api.torbox.app/v1/api/";
    private static final String MPV = "is.xyz.mpv";
    private static final int PLAY = 1;

    private final ExecutorService network = Executors.newFixedThreadPool(4);
    private WebView web;
    private volatile String playerResult = "";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true); // watch progress
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                // The bridge below must only ever be visible to our own page.
                return !url.startsWith("file:///android_asset/index.html");
            }
        });
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setBackgroundColor(0xFF0D0C16);
        setContentView(web);
        web.loadUrl("file:///android_asset/index.html");
    }

    /** Back closes the open title before it closes the app. */
    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        network.shutdownNow();
        web.destroy();
        super.onDestroy();
    }

    @Override
    protected void onActivityResult(int request, int code, Intent data) {
        if (request != PLAY) return;
        int position = data == null ? -1 : data.getIntExtra("position", -1);
        int duration = data == null ? -1 : data.getIntExtra("duration", -1);
        finishPlayback(code == RESULT_OK, position, duration);
    }

    private void finishPlayback(boolean ok, int position, int duration) {
        playerResult = "{\"ok\":" + ok + ",\"position\":" + position + ",\"duration\":" + duration + "}";
        js("window.tbResume && window.tbResume()");
    }

    private void js(final String script) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!isDestroyed()) web.evaluateJavascript(script, null);
            }
        });
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("tbstream", MODE_PRIVATE);
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[16384];
            for (int n; (n = in.read(buffer)) != -1; ) out.write(buffer, 0, n);
            return out.toString("UTF-8");
        } finally {
            in.close();
        }
    }

    private class Bridge {
        @JavascriptInterface
        public boolean hasKey() {
            return !prefs().getString("key", "").isEmpty();
        }

        @JavascriptInterface
        public void setKey(String key) {
            prefs().edit().putString("key", key).apply();
        }

        @JavascriptInterface
        public boolean playerInstalled() {
            try {
                getPackageManager().getPackageInfo(MPV, 0);
                return true;
            } catch (PackageManager.NameNotFoundException e) {
                return false;
            }
        }

        /** GET an API path, then call window.tbReply(id, status, body). Status 0 = no connection. */
        @JavascriptInterface
        public void request(final int id, final String path, final String candidateKey) {
            network.execute(new Runnable() {
                @Override
                public void run() {
                    int status = 0;
                    String body;
                    HttpURLConnection connection = null;
                    try {
                        String key = candidateKey.isEmpty() ? prefs().getString("key", "") : candidateKey;
                        String url = API + path;
                        if (path.contains("/requestdl?")) url += "&token=" + URLEncoder.encode(key, "UTF-8");
                        connection = (HttpURLConnection) new URL(url).openConnection();
                        connection.setConnectTimeout(30000);
                        connection.setReadTimeout(30000);
                        connection.setRequestProperty("Authorization", "Bearer " + key);
                        connection.setRequestProperty("User-Agent", "TB-Stream/1.0");
                        status = connection.getResponseCode();
                        body = read(status < 400 ? connection.getInputStream() : connection.getErrorStream());
                    } catch (Exception e) {
                        status = 0;
                        // Exception messages can contain the URL, and the URL can contain the key.
                        body = e.getClass().getSimpleName();
                    } finally {
                        if (connection != null) connection.disconnect();
                    }
                    js("window.tbReply(" + id + "," + status + "," + JSONObject.quote(body) + ")");
                }
            });
        }

        /** Returns "" if mpv is being started, otherwise the reason it cannot be. */
        @JavascriptInterface
        public String play(String url, String title, int positionMs, String subsJson) {
            if (!url.startsWith("https://")) return "TorBox did not return a secure link.";
            if (!playerInstalled()) return "Install the mpv-android app first.";
            final Intent intent = new Intent(Intent.ACTION_VIEW);
            intent.setDataAndType(Uri.parse(url), "video/any");
            intent.setPackage(MPV);
            intent.putExtra("title", title);
            intent.putExtra("position", positionMs);
            try {
                JSONArray list = new JSONArray(subsJson);
                Parcelable[] subs = new Parcelable[list.length()];
                for (int i = 0; i < subs.length; i++) subs[i] = Uri.parse(list.getString(i));
                intent.putExtra("subs", subs);
                if (subs.length > 0) intent.putExtra("subs.enable", new Parcelable[]{subs[0]});
            } catch (JSONException e) {
                return "Bad subtitle list.";
            }
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        startActivityForResult(intent, PLAY);
                    } catch (RuntimeException e) {
                        finishPlayback(false, -1, -1);
                    }
                }
            });
            return "";
        }

        @JavascriptInterface
        public String takeResult() {
            String result = playerResult;
            playerResult = "";
            return result;
        }
    }
}
