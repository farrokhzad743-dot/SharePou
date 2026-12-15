package ir.pouone.sharepou;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.integration.android.IntentIntegrator;
import com.google.zxing.integration.android.IntentResult;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.net.URLEncoder;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

/**
 * SharePou for Android. One file: a native shell (connect screen, QR scan, automatic PC discovery,
 * "Share to SharePou", self-update) around the web page that SharePou serves on the PC.
 */
public class MainActivity extends Activity {
    static final int REQ_FILE = 11, REQ_PERM = 12, REQ_CAM = 13;
    static final int BLUE = 0xFF0019B1, BLUE2 = 0xFF3A56FF;
    static final int PORT = 8765;
    static final String SITE = "https://sharepou.pouone.ir";
    static final String MIRROR = "https://github.com/farrokhzad743-dot/SharePou/releases/download/latest";
    static final String ACT_INSTALL = "ir.pouone.sharepou.INSTALL_RESULT";

    static class AuthException extends Exception {
    }

    final Handler main = new Handler(Looper.getMainLooper());
    SharedPreferences prefs;
    LinearLayout outer, updBar;
    FrameLayout root;
    ScrollView connectView;
    LinearLayout sendView, manualBox;
    WebView web;
    TextView status, sendText, sendInfo, updText;
    ProgressBar sendBar, updProg;
    Button updBtn, findBtn;
    EditText addrEdit, pinEdit;
    ValueCallback<Uri[]> fileCb;
    String base, token, sid, pcName, verName = "1.0.0";
    long verCode = 0;
    boolean fa, night;
    int cBg, cCard, cInk, cMut, cLine;
    volatile boolean cancelSend, discovering;
    long lastUpdCheck = 0;
    // update state
    String updUrlSite, updSha, updVer, updNotes;
    long updCode, updSize;
    boolean updBusy, wantInstall;
    File updFile;

    // ------------------------------------------------------------ helpers
    String s(String en, String faText) {
        return fa ? faText : en;
    }

    int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    void toast(String m) {
        Toast.makeText(this, m, Toast.LENGTH_LONG).show();
    }

    void ui(Runnable r) {
        main.post(r);
    }

    static String latin(String x) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < x.length(); i++) {
            char c = x.charAt(i);
            if (c >= '۰' && c <= '۹') c = (char) ('0' + (c - '۰'));
            else if (c >= '٠' && c <= '٩') c = (char) ('0' + (c - '٠'));
            b.append(c);
        }
        return b.toString();
    }

    LinearLayout.LayoutParams lp(int w, int h, int topDp) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h);
        p.topMargin = dp(topDp);
        return p;
    }

    GradientDrawable shape(int color, int radiusDp, int strokeColor) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) g.setStroke(dp(1), strokeColor);
        return g;
    }

    Button button(String text, boolean primary) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setStateListAnimator(null);
        if (primary) {
            GradientDrawable g = new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT, new int[]{BLUE, BLUE2});
            g.setCornerRadius(dp(14));
            b.setBackground(g);
            b.setTextColor(Color.WHITE);
        } else {
            b.setBackground(shape(cCard, 14, cLine));
            b.setTextColor(night ? 0xFF9DB0FF : BLUE);
        }
        return b;
    }

    TextView label(String text, int sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    EditText edit(String hint, int type) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setSingleLine(true);
        e.setInputType(type);
        e.setGravity(Gravity.CENTER);
        e.setTextColor(cInk);
        e.setHintTextColor(cMut);
        e.setBackground(shape(night ? 0xFF111946 : 0xFFF5F7FF, 12, cLine));
        e.setPadding(dp(12), dp(10), dp(12), dp(10));
        return e;
    }

    // ------------------------------------------------------------ lifecycle
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("sp", MODE_PRIVATE);
        base = prefs.getString("base", null);
        token = prefs.getString("token", null);
        sid = prefs.getString("sid", null);
        pcName = prefs.getString("pcname", "");
        fa = "fa".equals(Locale.getDefault().getLanguage());
        night = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        cBg = night ? 0xFF050820 : 0xFFF2F4FF;
        cCard = night ? 0xFF0D1338 : Color.WHITE;
        cInk = night ? 0xFFEDF0FF : 0xFF0B1030;
        cMut = night ? 0xFF9AA4DA : 0xFF626B96;
        cLine = night ? 0xFF1B2559 : 0xFFE2E7FB;
        try {
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            verName = pi.versionName;
            verCode = Build.VERSION.SDK_INT >= 28 ? pi.getLongVersionCode() : pi.versionCode;
        } catch (Exception e) {
            // keep defaults
        }
        getWindow().setStatusBarColor(cBg);
        getWindow().setNavigationBarColor(cBg);
        if (Build.VERSION.SDK_INT >= 23 && !night) {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        }
        outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setBackgroundColor(cBg);
        outer.setLayoutDirection(fa ? View.LAYOUT_DIRECTION_RTL : View.LAYOUT_DIRECTION_LTR);
        buildUpdateBar();
        root = new FrameLayout(this);
        outer.addView(root, new LinearLayout.LayoutParams(-1, 0, 1f));
        setContentView(outer);
        buildWeb();
        buildConnect();
        buildSend();
        if (Build.VERSION.SDK_INT < 29
                && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_PERM);
        }
        handle(getIntent());
        checkUpdate(false);
    }

    @Override
    protected void onNewIntent(Intent in) {
        super.onNewIntent(in);
        setIntent(in);
        handle(in);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (wantInstall && updFile != null && canInstall()) {
            wantInstall = false;
            install();
        } else if (System.currentTimeMillis() - lastUpdCheck > 6 * 3600 * 1000L) {
            checkUpdate(false);
        }
    }

    @Override
    public void onBackPressed() {
        if (sendView.getVisibility() == View.VISIBLE) {
            moveTaskToBack(true);
        } else if (web.getVisibility() == View.VISIBLE && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    // ------------------------------------------------------------ screens
    void buildUpdateBar() {
        updBar = new LinearLayout(this);
        updBar.setOrientation(LinearLayout.HORIZONTAL);
        updBar.setGravity(Gravity.CENTER_VERTICAL);
        updBar.setPadding(dp(14), dp(10), dp(14), dp(10));
        updBar.setBackground(shape(0xFF12A461, 0, 0));
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        updText = new TextView(this);
        updText.setTextColor(Color.WHITE);
        updText.setTextSize(14);
        updText.setTypeface(Typeface.DEFAULT_BOLD);
        col.addView(updText);
        updProg = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        updProg.setMax(100);
        updProg.setVisibility(View.GONE);
        col.addView(updProg, lp(-1, dp(6), 6));
        updBar.addView(col, new LinearLayout.LayoutParams(0, -2, 1f));
        updBtn = new Button(this);
        updBtn.setAllCaps(false);
        updBtn.setTextColor(0xFF0B7A49);
        updBtn.setBackground(shape(Color.WHITE, 10, 0));
        updBtn.setMinHeight(0);
        updBtn.setMinimumHeight(0);
        updBtn.setPadding(dp(16), dp(6), dp(16), dp(6));
        updBtn.setOnClickListener(v -> confirmUpdate());
        LinearLayout.LayoutParams bp = new LinearLayout.LayoutParams(-2, dp(38));
        bp.setMarginStart(dp(10));
        updBar.addView(updBtn, bp);
        updBar.setVisibility(View.GONE);
        outer.addView(updBar, new LinearLayout.LayoutParams(-1, -2));
    }

    void buildWeb() {
        web = new WebView(this);
        web.setBackgroundColor(cBg);
        web.setVisibility(View.GONE);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(false);
        ws.setUserAgentString(ws.getUserAgentString() + " SharePouApp/" + verName + (night ? " SharePouDark" : ""));
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String u = r.getUrl().toString();
                if (u.startsWith("sharepou://disconnect")) {
                    disconnect();
                    return true;
                }
                if (u.startsWith("sharepou://rediscover")) {
                    rediscover();
                    return true;
                }
                if (u.startsWith("sharepou://unpaired")) {
                    forget();
                    showConnect(s("This phone was removed from the PC. Pair again.", "این گوشی از کامپیوتر حذف شده است. دوباره جفت کنید."));
                    return true;
                }
                if (base != null && !u.startsWith(base)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(u)));
                    } catch (Exception e) {
                        // no app can open it
                    }
                    return true;
                }
                return false;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame() && !discovering) rediscover();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (fileCb != null) fileCb.onReceiveValue(null);
                fileCb = cb;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(Intent.createChooser(i, "SharePou"), REQ_FILE);
                } catch (Exception e) {
                    fileCb = null;
                    return false;
                }
                return true;
            }
        });
        web.setDownloadListener((url, ua, cd, mime, len) -> {
            try {
                String seg = Uri.parse(url).getLastPathSegment();
                String name = seg == null ? "file" : seg.replaceAll("[\\\\/:*?\"<>|]", "_");
                DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url));
                String ck = CookieManager.getInstance().getCookie(url);
                if (ck != null) r.addRequestHeader("Cookie", ck);
                if (token != null) r.addRequestHeader("X-Token", token);
                r.addRequestHeader("User-Agent", ua);
                r.setTitle(name);
                r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "SharePou/" + name);
                ((DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(r);
                toast(s("Downloading to Downloads/SharePou", "در حال دانلود در Downloads/SharePou"));
            } catch (Exception e) {
                toast(s("Download failed", "دانلود ناموفق بود"));
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
    }

    void buildConnect() {
        connectView = new ScrollView(this);
        connectView.setFillViewport(true);
        connectView.setBackgroundColor(cBg);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setGravity(Gravity.CENTER_HORIZONTAL);
        connectView.addView(col, new FrameLayout.LayoutParams(-1, -2));

        // hero
        LinearLayout hero = new LinearLayout(this);
        hero.setOrientation(LinearLayout.VERTICAL);
        hero.setGravity(Gravity.CENTER_HORIZONTAL);
        hero.setPadding(dp(24), dp(40), dp(24), dp(40));
        GradientDrawable hg = new GradientDrawable(GradientDrawable.Orientation.TL_BR, new int[]{0xFF0019B1, 0xFF2A45F5, 0xFF5B75FF});
        hg.setCornerRadii(new float[]{0, 0, 0, 0, dp(32), dp(32), dp(32), dp(32)});
        hero.setBackground(hg);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        hero.addView(logo, new LinearLayout.LayoutParams(dp(84), dp(84)));
        hero.addView(label("SharePou", 28, Color.WHITE, true), lp(-2, -2, 12));
        hero.addView(label(s("Send files and text between phone and PC", "ارسال فایل و متن بین موبایل و کامپیوتر"),
                14, 0xCCFFFFFF, false), lp(-2, -2, 4));
        col.addView(hero, new LinearLayout.LayoutParams(-1, -2));

        // card
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        card.setPadding(dp(20), dp(20), dp(20), dp(20));
        card.setBackground(shape(cCard, 20, cLine));
        LinearLayout.LayoutParams cp = new LinearLayout.LayoutParams(-1, -2);
        cp.setMargins(dp(16), dp(-24), dp(16), 0);
        col.addView(card, cp);

        card.addView(label(s("1  Open SharePou on your PC", "۱  SharePou را روی کامپیوتر باز کنید"), 15, cInk, true), lp(-2, -2, 0));
        card.addView(label(s("2  Scan the QR code shown there", "۲  کد QR نمایش‌داده‌شده را اسکن کنید"), 15, cInk, true), lp(-2, -2, 6));
        Button scan = button(s("Scan QR code", "اسکن کد QR"), true);
        scan.setOnClickListener(v -> scan());
        card.addView(scan, lp(-1, dp(54), 18));
        findBtn = button(s("Find my PC automatically", "پیدا کردن خودکار کامپیوتر"), false);
        findBtn.setOnClickListener(v -> discoverForPairing());
        card.addView(findBtn, lp(-1, dp(50), 10));
        TextView man = label(s("Enter address and PIN manually", "ورود دستی نشانی و رمز"), 14, cMut, false);
        man.setPadding(0, dp(12), 0, dp(4));
        man.setOnClickListener(v -> manualBox.setVisibility(manualBox.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        card.addView(man, lp(-2, -2, 8));
        manualBox = new LinearLayout(this);
        manualBox.setOrientation(LinearLayout.VERTICAL);
        manualBox.setVisibility(View.GONE);
        addrEdit = edit("192.168.1.5:8765", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        manualBox.addView(addrEdit, lp(-1, -2, 4));
        pinEdit = edit(s("PIN", "رمز"), InputType.TYPE_CLASS_NUMBER);
        pinEdit.setFilters(new InputFilter[]{new InputFilter.LengthFilter(6)});
        manualBox.addView(pinEdit, lp(-1, -2, 8));
        Button go = button(s("Connect", "اتصال"), false);
        go.setOnClickListener(v -> manual());
        manualBox.addView(go, lp(-1, dp(48), 10));
        card.addView(manualBox, new LinearLayout.LayoutParams(-1, -2));
        status = label("", 14, 0xFFD9363E, false);
        col.addView(status, lp(-2, -2, 16));
        TextView ver = label("v" + verName + " · pouone.ir", 12, cMut, false);
        col.addView(ver, lp(-2, -2, 12));
        root.addView(connectView, new FrameLayout.LayoutParams(-1, -1));
        connectView.setVisibility(View.GONE);
    }

    void buildSend() {
        sendView = new LinearLayout(this);
        sendView.setOrientation(LinearLayout.VERTICAL);
        sendView.setGravity(Gravity.CENTER);
        sendView.setPadding(dp(32), dp(32), dp(32), dp(32));
        sendView.setBackgroundColor(cBg);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        sendView.addView(logo, new LinearLayout.LayoutParams(dp(72), dp(72)));
        sendText = label("", 16, cInk, true);
        sendView.addView(sendText, lp(-2, -2, 16));
        sendBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        sendBar.setMax(100);
        sendView.addView(sendBar, lp(-1, -2, 16));
        sendInfo = label("", 13, cMut, false);
        sendView.addView(sendInfo, lp(-2, -2, 6));
        Button cancel = button(s("Cancel", "لغو"), false);
        cancel.setOnClickListener(v -> cancelSend = true);
        sendView.addView(cancel, lp(-2, dp(46), 20));
        root.addView(sendView, new FrameLayout.LayoutParams(-1, -1));
        sendView.setVisibility(View.GONE);
    }

    void showConnect(String msg) {
        web.stopLoading();
        web.loadUrl("about:blank");
        web.setVisibility(View.GONE);
        sendView.setVisibility(View.GONE);
        connectView.setVisibility(View.VISIBLE);
        status.setText(msg);
    }

    void openWeb() {
        connectView.setVisibility(View.GONE);
        sendView.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(base + "/?t=" + Uri.encode(token));
    }

    void forget() {
        prefs.edit().clear().apply();
        base = null;
        token = null;
        sid = null;
        CookieManager.getInstance().removeAllCookies(null);
    }

    void disconnect() {
        forget();
        showConnect("");
    }

    // ------------------------------------------------------------ pairing
    void scan() {
        if (Build.VERSION.SDK_INT >= 23
                && checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAM);
            return;
        }
        try {
            IntentIntegrator i = new IntentIntegrator(this);
            i.setDesiredBarcodeFormats(IntentIntegrator.QR_CODE);
            i.setPrompt(s("Scan the QR code on your PC", "کد QR روی کامپیوتر را اسکن کنید"));
            i.setBeepEnabled(false);
            i.setOrientationLocked(false);
            i.initiateScan();
        } catch (Exception e) {
            status.setText(s("Camera could not start. Use 'Find my PC automatically' or enter the address manually.",
                    "دوربین باز نشد. «پیدا کردن خودکار» یا ورود دستی را امتحان کنید."));
        }
    }

    @Override
    public void onRequestPermissionsResult(int req, String[] perms, int[] res) {
        super.onRequestPermissionsResult(req, perms, res);
        if (req == REQ_CAM) {
            if (res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED) {
                scan();
            } else {
                status.setText(s("Camera permission denied. Allow it in Settings, or use 'Find my PC automatically'.",
                        "دسترسی دوربین داده نشد. از تنظیمات اجازه دهید یا «پیدا کردن خودکار» را بزنید."));
                manualBox.setVisibility(View.VISIBLE);
            }
        }
    }

    void pair(String text) {
        try {
            Uri u = Uri.parse(text.trim());
            String k = u.getQueryParameter("k");
            if (!"http".equals(u.getScheme()) || u.getHost() == null || k == null) throw new Exception("bad");
            int port = u.getPort() < 0 ? PORT : u.getPort();
            pairWith("http://" + u.getHost() + ":" + port, k);
        } catch (Exception e) {
            status.setText(s("This is not a SharePou code", "این کد SharePou نیست"));
        }
    }

    void manual() {
        String a = latin(addrEdit.getText().toString().trim());
        String p = latin(pinEdit.getText().toString().trim());
        if (a.length() == 0 || p.length() == 0) {
            status.setText(s("Enter the address and PIN shown on the PC", "نشانی و رمز نمایش‌داده‌شده روی کامپیوتر را وارد کنید"));
            return;
        }
        a = a.replaceFirst("^https?://", "").replaceAll("/.*$", "");
        if (!a.contains(":")) a = a + ":" + PORT;
        pairWith("http://" + a, p);
    }

    void pairWith(final String b, final String pin) {
        status.setTextColor(cMut);
        status.setText(s("Connecting…", "در حال اتصال…"));
        new Thread(() -> {
            String err = null;
            try {
                JSONObject body = new JSONObject();
                body.put("pin", pin);
                body.put("name", Build.MODEL == null ? "Android" : Build.MODEL);
                HttpURLConnection c = (HttpURLConnection) new URL(b + "/api/pair").openConnection();
                c.setConnectTimeout(5000);
                c.setReadTimeout(8000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("X-SP", "1");
                byte[] data = body.toString().getBytes("UTF-8");
                c.setFixedLengthStreamingMode(data.length);
                OutputStream o = c.getOutputStream();
                o.write(data);
                o.close();
                int code = c.getResponseCode();
                if (code == 200) {
                    JSONObject j = new JSONObject(readAll(c.getInputStream()));
                    final String tk = j.getString("token"), id = j.optString("id"), nm = j.optString("name");
                    c.disconnect();
                    ui(() -> {
                        base = b;
                        token = tk;
                        sid = id;
                        pcName = nm;
                        prefs.edit().putString("base", b).putString("token", tk).putString("sid", id).putString("pcname", nm).apply();
                        openWeb();
                        Runnable pending = pendingShare;
                        pendingShare = null;
                        if (pending != null) pending.run();
                    });
                    return;
                }
                c.disconnect();
                err = code == 429 ? s("Too many wrong tries. Wait a minute.", "تلاش بیش از حد. یک دقیقه صبر کنید.")
                        : s("Wrong PIN. Check the PIN on the PC.", "رمز اشتباه است. رمز روی کامپیوتر را بررسی کنید.");
            } catch (Exception e) {
                err = s("Can't reach the PC. Same Wi-Fi? SharePou open? Firewall?",
                        "به کامپیوتر وصل نشد. هر دو روی یک Wi-Fi هستند؟ SharePou باز است؟ فایروال؟");
            }
            final String m = err;
            ui(() -> {
                status.setTextColor(0xFFD9363E);
                status.setText(m);
            });
        }).start();
    }

    Runnable pendingShare;

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req == REQ_FILE) {
            if (fileCb != null) {
                fileCb.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(res, data));
                fileCb = null;
            }
            return;
        }
        IntentResult r = IntentIntegrator.parseActivityResult(req, res, data);
        if (r != null && r.getContents() != null) {
            pair(r.getContents());
        } else {
            super.onActivityResult(req, res, data);
        }
    }

    // ------------------------------------------------------------ discovery
    static String readAll(InputStream in) throws IOException {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        byte[] b = new byte[4096];
        int n;
        while ((n = in.read(b)) != -1 && o.size() < 1 << 20) o.write(b, 0, n);
        in.close();
        return o.toString("UTF-8");
    }

    static List<String> localPrefixes() {
        List<String> out = new ArrayList<String>();
        try {
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InetAddress a : Collections.list(ni.getInetAddresses())) {
                    if (a instanceof Inet4Address && a.isSiteLocalAddress()) {
                        String h = a.getHostAddress();
                        out.add(h.substring(0, h.lastIndexOf('.') + 1));
                    }
                }
            }
        } catch (Exception e) {
            // none
        }
        return out;
    }

    /** Finds SharePou servers on the phone's /24 networks. Returns "ip:port|id|name" entries. */
    static List<String> scanLan(final String wantId) {
        final List<String> found = Collections.synchronizedList(new ArrayList<String>());
        final AtomicBoolean stop = new AtomicBoolean(false);
        ExecutorService ex = Executors.newFixedThreadPool(64);
        for (final String pre : localPrefixes()) {
            for (int i = 1; i < 255; i++) {
                final String host = pre + i;
                ex.execute(() -> {
                    if (stop.get()) return;
                    try {
                        HttpURLConnection c = (HttpURLConnection) new URL("http://" + host + ":" + PORT + "/api/ping").openConnection();
                        c.setConnectTimeout(450);
                        c.setReadTimeout(900);
                        if (c.getResponseCode() == 200) {
                            JSONObject j = new JSONObject(readAll(c.getInputStream()));
                            if ("SharePou".equals(j.optString("app"))) {
                                found.add(host + ":" + PORT + "|" + j.optString("id") + "|" + j.optString("name"));
                                if (wantId != null && wantId.equals(j.optString("id"))) stop.set(true);
                            }
                        }
                        c.disconnect();
                    } catch (Exception e) {
                        // not a SharePou host
                    }
                });
            }
        }
        ex.shutdown();
        try {
            ex.awaitTermination(20, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            // return what we have
        }
        ex.shutdownNow();
        return found;
    }

    /** The PC's address changed (new Wi-Fi / DHCP): find it again by its id and keep the saved pairing. */
    void rediscover() {
        if (discovering || token == null) {
            if (token == null) showConnect("");
            return;
        }
        discovering = true;
        web.stopLoading();
        web.loadUrl("about:blank");
        web.setVisibility(View.GONE);
        connectView.setVisibility(View.VISIBLE);
        status.setTextColor(cMut);
        status.setText(s("Looking for your PC…", "در حال جستجوی کامپیوتر…"));
        final String id = sid;
        new Thread(() -> {
            List<String> f = scanLan(id);
            String hit = null;
            for (String x : f) {
                String[] p = x.split("\\|", -1);
                if (id == null || id.length() == 0 || p[1].equals(id)) {
                    hit = p[0];
                    break;
                }
            }
            final String h = hit;
            ui(() -> {
                discovering = false;
                if (h != null) {
                    base = "http://" + h;
                    prefs.edit().putString("base", base).apply();
                    openWeb();
                } else {
                    status.setTextColor(0xFFD9363E);
                    status.setText(s("Can't find your PC. Is SharePou running on the same Wi-Fi?",
                            "کامپیوتر پیدا نشد. SharePou باز است و روی همان Wi-Fi هستید؟"));
                }
            });
        }).start();
    }

    void discoverForPairing() {
        if (discovering) return;
        discovering = true;
        findBtn.setEnabled(false);
        status.setTextColor(cMut);
        status.setText(s("Looking for PCs on this network…", "در حال جستجوی کامپیوتر در این شبکه…"));
        new Thread(() -> {
            final List<String> f = scanLan(null);
            ui(() -> {
                discovering = false;
                findBtn.setEnabled(true);
                if (f.isEmpty()) {
                    status.setTextColor(0xFFD9363E);
                    status.setText(s("No PC found. Same Wi-Fi? Allow SharePou in Windows Firewall (private networks).",
                            "کامپیوتری پیدا نشد. روی یک Wi-Fi هستید؟ در فایروال ویندوز اجازهٔ SharePou را بدهید (شبکه خصوصی)."));
                    return;
                }
                String[] p = f.get(0).split("\\|", -1);
                addrEdit.setText(p[0]);
                manualBox.setVisibility(View.VISIBLE);
                pinEdit.requestFocus();
                status.setTextColor(0xFF12A461);
                status.setText(s("Found " + p[2] + ". Enter the PIN shown on the PC.", p[2] + " پیدا شد. رمز نمایش‌داده‌شده روی کامپیوتر را وارد کنید."));
            });
        }).start();
    }

    // ------------------------------------------------------------ "Share to SharePou"
    void handle(Intent in) {
        String act = in == null ? null : in.getAction();
        if (in != null && ACT_INSTALL.equals(act)) {
            onInstallResult(in);
            handleDefault();
            return;
        }
        if (Intent.ACTION_SEND.equals(act) || Intent.ACTION_SEND_MULTIPLE.equals(act)) {
            final ArrayList<Uri> uris = new ArrayList<Uri>();
            if (Intent.ACTION_SEND.equals(act)) {
                Uri u = (Uri) in.getParcelableExtra(Intent.EXTRA_STREAM);
                if (u != null) uris.add(u);
                else if (in.getStringExtra(Intent.EXTRA_TEXT) != null) {
                    sendTextToPc(in.getStringExtra(Intent.EXTRA_TEXT));
                    setIntent(new Intent());
                    return;
                }
            } else {
                ArrayList<Uri> l = in.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (l != null) uris.addAll(l);
            }
            setIntent(new Intent());
            if (uris.isEmpty()) {
                toast(s("Nothing to send", "چیزی برای ارسال نیست"));
            } else if (token == null) {
                pendingShare = () -> sendFiles(uris);
                showConnect(s("Connect to your PC first; the files will be sent right after", "اول به کامپیوتر وصل شوید؛ فایل‌ها بلافاصله بعد از آن ارسال می‌شوند"));
                return;
            } else {
                sendFiles(uris);
                return;
            }
        }
        handleDefault();
    }

    void handleDefault() {
        if (sendView.getVisibility() == View.VISIBLE) return;
        if (token != null && base != null) {
            if (web.getVisibility() != View.VISIBLE) openWeb();
        } else if (connectView.getVisibility() != View.VISIBLE) {
            showConnect("");
        }
    }

    void sendTextToPc(final String text) {
        if (token == null) {
            showConnect(s("Connect to your PC first", "اول به کامپیوتر وصل شوید"));
            return;
        }
        final String b = base, tk = token;
        new Thread(() -> {
            boolean ok = false;
            try {
                JSONObject body = new JSONObject();
                body.put("text", text);
                HttpURLConnection c = (HttpURLConnection) new URL(b + "/api/text").openConnection();
                c.setConnectTimeout(5000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("X-SP", "1");
                c.setRequestProperty("X-Token", tk);
                byte[] d = body.toString().getBytes("UTF-8");
                c.setFixedLengthStreamingMode(d.length);
                OutputStream o = c.getOutputStream();
                o.write(d);
                o.close();
                ok = c.getResponseCode() == 200;
                c.disconnect();
            } catch (Exception e) {
                // reported below
            }
            final boolean k = ok;
            ui(() -> {
                toast(k ? s("Text sent to the PC", "متن به کامپیوتر ارسال شد") : s("Sending failed", "ارسال ناموفق بود"));
                handleDefault();
            });
        }).start();
    }

    void setSend(final String text, final int pct, final String info) {
        ui(() -> {
            sendText.setText(text);
            sendBar.setProgress(pct);
            sendInfo.setText(info);
        });
    }

    void sendFiles(final ArrayList<Uri> uris) {
        connectView.setVisibility(View.GONE);
        web.setVisibility(View.GONE);
        sendView.setVisibility(View.VISIBLE);
        cancelSend = false;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        final String b = base, tk = token;
        new Thread(() -> {
            int okc = 0;
            String err = null;
            boolean auth = false;
            for (int i = 0; i < uris.size() && !cancelSend; i++) {
                String name = queryName(uris.get(i));
                String head = s("Sending ", "در حال ارسال ") + (i + 1) + "/" + uris.size() + "\n" + name;
                setSend(head, 0, "");
                try {
                    upload(b, tk, uris.get(i), name, head);
                    okc++;
                } catch (AuthException e) {
                    auth = true;
                    err = s("This phone is no longer paired. Scan the QR code again.", "این گوشی دیگر جفت نیست. دوباره QR را اسکن کنید.");
                    break;
                } catch (Exception e) {
                    if (!cancelSend) err = s("Sending failed: ", "ارسال ناموفق بود: ") + e.getMessage();
                    break;
                }
            }
            finishSend(okc, err, auth);
        }).start();
    }

    void finishSend(final int okc, final String err, final boolean auth) {
        ui(() -> {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            if (auth) {
                forget();
                showConnect(err);
                return;
            }
            if (okc > 0) toast(s("Sent " + okc + " file(s) to the PC", okc + " فایل به کامپیوتر ارسال شد"));
            if (err != null) toast(err);
            openWeb();
        });
    }

    void upload(String b, String tk, Uri uri, String name, String head) throws Exception {
        long size = querySize(uri);
        File tmp = null;
        InputStream in = null;
        try {
            if (size < 0) {  // unknown length: stage in cache so the server gets a Content-Length
                tmp = File.createTempFile("sp", ".tmp", getCacheDir());
                InputStream src = getContentResolver().openInputStream(uri);
                if (src == null) throw new IOException("cannot open file");
                OutputStream o = new FileOutputStream(tmp);
                byte[] cb = new byte[65536];
                int k;
                while ((k = src.read(cb)) != -1) o.write(cb, 0, k);
                o.close();
                src.close();
                size = tmp.length();
                in = new FileInputStream(tmp);
            } else {
                in = getContentResolver().openInputStream(uri);
            }
            if (in == null) throw new IOException("cannot open file");
            HttpURLConnection c = (HttpURLConnection) new URL(b + "/upload").openConnection();
            c.setConnectTimeout(8000);
            c.setReadTimeout(120000);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(size);
            c.setRequestProperty("X-Name", URLEncoder.encode(name, "UTF-8").replace("+", "%20"));
            c.setRequestProperty("X-Token", tk);
            c.setRequestProperty("X-SP", "1");
            c.setRequestProperty("Content-Type", "application/octet-stream");
            OutputStream out = c.getOutputStream();
            byte[] buf = new byte[65536];
            long sent = 0, last = 0, t0 = System.currentTimeMillis();
            int n;
            while ((n = in.read(buf)) != -1) {
                if (cancelSend) {
                    c.disconnect();
                    throw new IOException("cancelled");
                }
                out.write(buf, 0, n);
                sent += n;
                long now = System.currentTimeMillis();
                if (now - last > 250 && size > 0) {
                    last = now;
                    double sp = sent / Math.max(0.001, (now - t0) / 1000.0);
                    setSend(head, (int) (sent * 100 / size), human((long) sp) + "/s  ·  " + human(sent) + " / " + human(size));
                }
            }
            out.flush();
            out.close();
            int code = c.getResponseCode();
            c.disconnect();
            if (code == 401 || code == 429) throw new AuthException();
            if (code != 200) throw new IOException("HTTP " + code);
            setSend(head, 100, "");
        } finally {
            if (in != null) {
                try {
                    in.close();
                } catch (IOException e) {
                    // ignore
                }
            }
            if (tmp != null) tmp.delete();
        }
    }

    static String human(long n) {
        if (n < 1024) return n + " B";
        if (n < 1048576) return (n / 1024) + " KB";
        if (n < 1073741824L) return String.format(Locale.US, "%.1f MB", n / 1048576.0);
        return String.format(Locale.US, "%.2f GB", n / 1073741824.0);
    }

    String queryName(Uri u) {
        String n = null;
        Cursor c = null;
        try {
            c = getContentResolver().query(u, null, null, null, null);
            if (c != null && c.moveToFirst()) {
                int i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (i >= 0) n = c.getString(i);
            }
        } catch (Exception e) {
            // fall through to the path segment
        } finally {
            if (c != null) c.close();
        }
        if (n == null || n.length() == 0) {
            n = u.getLastPathSegment();
            if (n == null) n = "file";
        }
        return n;
    }

    long querySize(Uri u) {
        long size = -1;
        Cursor c = null;
        try {
            c = getContentResolver().query(u, null, null, null, null);
            if (c != null && c.moveToFirst()) {
                int i = c.getColumnIndex(OpenableColumns.SIZE);
                if (i >= 0 && !c.isNull(i)) size = c.getLong(i);
            }
        } catch (Exception e) {
            // unknown size
        } finally {
            if (c != null) c.close();
        }
        return size;
    }

    // ------------------------------------------------------------ self-update
    static byte[] httpGet(String url, int max) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(6000);
        c.setReadTimeout(10000);
        c.setRequestProperty("Cache-Control", "no-cache");
        if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
        InputStream in = c.getInputStream();
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        byte[] b = new byte[8192];
        int n;
        while ((n = in.read(b)) != -1) {
            o.write(b, 0, n);
            if (o.size() > max) throw new IOException("too big");
        }
        in.close();
        return o.toByteArray();
    }

    /** Looks for android.json on the site, then on the GitHub mirror. Only shows the banner; nothing installs without a tap. */
    void checkUpdate(final boolean manual) {
        if (updBusy) return;
        lastUpdCheck = System.currentTimeMillis();
        new Thread(() -> {
            for (String root : new String[]{SITE, MIRROR}) {
                try {
                    JSONObject j = new JSONObject(new String(httpGet(root + "/android.json", 65536), "UTF-8"));
                    final long code = j.getLong("code");
                    final String sha = j.getString("sha256").toLowerCase(Locale.US);
                    final long size = j.getLong("size");
                    if (!sha.matches("[0-9a-f]{64}") || size <= 0 || size > 400000000L) throw new IOException("bad manifest");
                    final String ver = j.optString("version", String.valueOf(code)), notes = j.optString("notes", "");
                    final String origin = root;
                    ui(() -> {
                        if (code > verCode) {
                            updCode = code;
                            updSha = sha;
                            updSize = size;
                            updVer = ver;
                            updNotes = notes;
                            updUrlSite = origin + "/SharePou-android.apk";
                            showUpdBanner(s("Version " + ver + " is ready", "نسخهٔ " + ver + " آماده است"), s("Update", "بروزرسانی"), true);
                        } else if (manual) {
                            toast(s("You have the latest version", "آخرین نسخه را دارید"));
                        }
                    });
                    return;
                } catch (Exception e) {
                    // try the next source
                }
            }
        }).start();
    }

    void showUpdBanner(String text, String btn, boolean enabled) {
        updBar.setVisibility(View.VISIBLE);
        updText.setText(text);
        updBtn.setText(btn);
        updBtn.setVisibility(enabled ? View.VISIBLE : View.GONE);
    }

    void confirmUpdate() {
        if (updBusy || updSha == null) return;
        String msg = s("Version " + updVer + " (" + human(updSize) + ") will be downloaded and installed over the current one. Your pairing stays.",
                "نسخهٔ " + updVer + " (" + human(updSize) + ") دانلود و روی نسخهٔ فعلی نصب می‌شود. جفت‌شدن شما حفظ می‌شود.");
        if (updNotes != null && updNotes.length() > 0) msg += "\n\n" + updNotes;
        new AlertDialog.Builder(this)
                .setTitle(s("Update SharePou", "بروزرسانی SharePou"))
                .setMessage(msg)
                .setPositiveButton(s("Update", "بروزرسانی"), (d, w) -> downloadUpdate())
                .setNegativeButton(s("Later", "بعداً"), null)
                .show();
    }

    void downloadUpdate() {
        updBusy = true;
        showUpdBanner(s("Downloading the update…", "در حال دانلود بروزرسانی…"), "", false);
        updProg.setVisibility(View.VISIBLE);
        updProg.setProgress(0);
        final String url = updUrlSite;
        new Thread(() -> {
            String err = null;
            File f = new File(getCacheDir(), "update.apk");
            try {
                String[] urls = url.startsWith(SITE) ? new String[]{SITE + "/SharePou-android.apk", MIRROR + "/SharePou-android.apk"}
                        : new String[]{url};
                boolean done = false;
                for (String u : urls) {
                    try {
                        dl(u, f);
                        done = true;
                        break;
                    } catch (IOException e) {
                        err = e.getMessage();
                    }
                }
                if (!done) throw new IOException(err == null ? "download" : err);
                err = null;
            } catch (Exception e) {
                err = e.getMessage() == null ? "error" : e.getMessage();
            }
            final String er = err;
            final File ff = f;
            ui(() -> {
                updProg.setVisibility(View.GONE);
                updBusy = false;
                if (er != null) {
                    ff.delete();
                    showUpdBanner(s("Update failed: ", "بروزرسانی ناموفق بود: ") + er, s("Retry", "تلاش دوباره"), true);
                    return;
                }
                updFile = ff;
                install();
            });
        }).start();
    }

    void dl(String url, File f) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(20000);
        if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        InputStream in = c.getInputStream();
        OutputStream out = new FileOutputStream(f);
        byte[] b = new byte[65536];
        long got = 0, last = 0;
        int n;
        while ((n = in.read(b)) != -1) {
            got += n;
            if (got > updSize) throw new IOException("size mismatch");
            md.update(b, 0, n);
            out.write(b, 0, n);
            long now = System.currentTimeMillis();
            if (now - last > 200) {
                last = now;
                final int pct = (int) (got * 100 / updSize);
                ui(() -> updProg.setProgress(pct));
            }
        }
        out.close();
        in.close();
        if (got != updSize) throw new IOException("size mismatch");
        StringBuilder hex = new StringBuilder();
        for (byte x : md.digest()) hex.append(String.format("%02x", x));
        if (!hex.toString().equals(updSha)) throw new IOException("checksum mismatch");
    }

    boolean canInstall() {
        return Build.VERSION.SDK_INT < 26 || getPackageManager().canRequestPackageInstalls();
    }

    void install() {
        if (updFile == null || !updFile.exists()) return;
        if (!canInstall()) {
            wantInstall = true;
            toast(s("Allow SharePou to install updates, then come back", "اجازهٔ نصب بروزرسانی را به SharePou بدهید و برگردید"));
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getPackageName())));
            } catch (Exception e) {
                toast(s("Open Settings > Apps > SharePou > Install unknown apps", "تنظیمات > برنامه‌ها > SharePou > نصب برنامهٔ ناشناس"));
            }
            return;
        }
        showUpdBanner(s("Installing…", "در حال نصب…"), "", false);
        final File f = updFile;
        new Thread(() -> {
            try {
                PackageInstaller pi = getPackageManager().getPackageInstaller();
                PackageInstaller.SessionParams sp = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                int id = pi.createSession(sp);
                PackageInstaller.Session se = pi.openSession(id);
                InputStream in = new FileInputStream(f);
                OutputStream out = se.openWrite("sharepou.apk", 0, f.length());
                byte[] b = new byte[65536];
                int n;
                while ((n = in.read(b)) != -1) out.write(b, 0, n);
                se.fsync(out);
                out.close();
                in.close();
                Intent i = new Intent(this, MainActivity.class).setAction(ACT_INSTALL).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
                int fl = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                PendingIntent pend = PendingIntent.getActivity(this, id, i, fl);
                se.commit(pend.getIntentSender());
                se.close();
            } catch (Exception e) {
                final String m = e.getMessage();
                ui(() -> showUpdBanner(s("Install failed: ", "نصب ناموفق بود: ") + m, s("Retry", "تلاش دوباره"), true));
            }
        }).start();
    }

    void onInstallResult(Intent in) {
        int st = in.getIntExtra(PackageInstaller.EXTRA_STATUS, -999);
        if (st == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = (Intent) in.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) {
                try {
                    startActivity(confirm);
                } catch (Exception e) {
                    toast(s("Could not open the installer", "نصب‌کننده باز نشد"));
                }
            }
        } else if (st == PackageInstaller.STATUS_SUCCESS) {
            updBar.setVisibility(View.GONE);
        } else if (st != -999) {
            String m = in.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
            showUpdBanner(s("Install failed: ", "نصب ناموفق بود: ") + (m == null ? st : m), s("Retry", "تلاش دوباره"), true);
        }
        setIntent(new Intent());
    }
}
