package ir.pouone.sharepou;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.OpenableColumns;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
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

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.Locale;

/**
 * SharePou for Android. One file: the app is a thin shell around the web page served by
 * SharePou on the PC (scan QR -> web UI), plus "Share to SharePou" from any app.
 */
public class MainActivity extends Activity {
    static final int REQ_FILE = 11;
    static final int REQ_PERM = 12;
    static final int BLUE = 0xFF0019B1;

    static class AuthException extends Exception {
    }

    SharedPreferences prefs;
    FrameLayout root;
    ScrollView connectView;
    LinearLayout sendView;
    WebView web;
    TextView status, sendText;
    ProgressBar sendBar;
    EditText addrEdit, pinEdit;
    ValueCallback<Uri[]> fileCb;
    String base, pin;
    boolean fa;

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

    Button button(String text, boolean primary) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(16);
        GradientDrawable g = new GradientDrawable();
        g.setCornerRadius(dp(12));
        if (primary) {
            g.setColor(BLUE);
            b.setTextColor(Color.WHITE);
        } else {
            g.setColor(Color.TRANSPARENT);
            g.setStroke(dp(1), 0xFFC9D0F2);
            b.setTextColor(BLUE);
        }
        b.setBackground(g);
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

    // ------------------------------------------------------------ lifecycle
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("sp", MODE_PRIVATE);
        base = prefs.getString("base", null);
        pin = prefs.getString("pin", null);
        fa = "fa".equals(Locale.getDefault().getLanguage());
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.WHITE);
        root.setLayoutDirection(fa ? View.LAYOUT_DIRECTION_RTL : View.LAYOUT_DIRECTION_LTR);
        setContentView(root);
        buildWeb();
        buildConnect();
        buildSend();
        if (Build.VERSION.SDK_INT < 29
                && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_PERM);
        }
        handle(getIntent());
    }

    @Override
    protected void onNewIntent(Intent in) {
        super.onNewIntent(in);
        handle(in);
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
    void buildWeb() {
        web = new WebView(this);
        web.setVisibility(View.GONE);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(false);
        ws.setUserAgentString(ws.getUserAgentString() + " SharePouApp");
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String u = r.getUrl().toString();
                if (u.startsWith("sharepou://")) {
                    disconnect();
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
                if (r.isForMainFrame()) {
                    showConnect(s("Can't reach the PC. Is SharePou running, on the same Wi-Fi?",
                            "به کامپیوتر وصل نشد. SharePou باز است و هر دو روی یک Wi-Fi هستند؟"));
                }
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
        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String ua, String cd, String mime, long len) {
                try {
                    String seg = Uri.parse(url).getLastPathSegment();
                    String name = seg == null ? "file" : seg.replaceAll("[\\\\/:*?\"<>|]", "_");
                    DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url));
                    String ck = CookieManager.getInstance().getCookie(url);
                    if (ck != null) r.addRequestHeader("Cookie", ck);
                    r.addRequestHeader("User-Agent", ua);
                    r.setTitle(name);
                    r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "SharePou/" + name);
                    ((DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(r);
                    toast(s("Downloading to Downloads/SharePou", "در حال دانلود در Downloads/SharePou"));
                } catch (Exception e) {
                    toast(s("Download failed", "دانلود ناموفق بود"));
                }
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
    }

    void buildConnect() {
        connectView = new ScrollView(this);
        connectView.setFillViewport(true);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setGravity(Gravity.CENTER_HORIZONTAL);
        col.setPadding(dp(24), dp(36), dp(24), dp(24));
        connectView.addView(col, new FrameLayout.LayoutParams(-1, -2));

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        col.addView(logo, new LinearLayout.LayoutParams(dp(96), dp(96)));
        col.addView(label("SharePou", 26, BLUE, true), lp(-2, -2, 12));
        col.addView(label(s("Open SharePou on your PC, then scan the QR code shown there.",
                "SharePou را روی کامپیوتر باز کنید و کد QR نمایش‌داده‌شده را اسکن کنید."),
                15, 0xFF5D6591, false), lp(-2, -2, 8));

        Button scan = button(s("Scan QR code", "اسکن کد QR"), true);
        scan.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                scan();
            }
        });
        col.addView(scan, lp(-1, dp(52), 24));

        col.addView(label(s("or enter manually", "یا دستی وارد کنید"), 14, 0xFF5D6591, false), lp(-2, -2, 24));
        addrEdit = new EditText(this);
        addrEdit.setHint("192.168.1.5:8765");
        addrEdit.setSingleLine(true);
        addrEdit.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        addrEdit.setGravity(Gravity.CENTER);
        col.addView(addrEdit, lp(-1, -2, 8));
        pinEdit = new EditText(this);
        pinEdit.setHint(s("PIN", "رمز"));
        pinEdit.setSingleLine(true);
        pinEdit.setInputType(InputType.TYPE_CLASS_NUMBER);
        pinEdit.setFilters(new InputFilter[]{new InputFilter.LengthFilter(6)});
        pinEdit.setGravity(Gravity.CENTER);
        col.addView(pinEdit, lp(-1, -2, 0));
        Button go = button(s("Connect", "اتصال"), false);
        go.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                manual();
            }
        });
        col.addView(go, lp(-1, dp(48), 12));
        status = label("", 14, 0xFFC62828, false);
        col.addView(status, lp(-2, -2, 16));
        root.addView(connectView, new FrameLayout.LayoutParams(-1, -1));
        connectView.setVisibility(View.GONE);
    }

    void buildSend() {
        sendView = new LinearLayout(this);
        sendView.setOrientation(LinearLayout.VERTICAL);
        sendView.setGravity(Gravity.CENTER);
        sendView.setPadding(dp(32), dp(32), dp(32), dp(32));
        sendView.setBackgroundColor(Color.WHITE);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        sendView.addView(logo, new LinearLayout.LayoutParams(dp(72), dp(72)));
        sendText = label("", 16, Color.BLACK, false);
        sendView.addView(sendText, lp(-2, -2, 16));
        sendBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        sendBar.setMax(100);
        sendView.addView(sendBar, lp(-1, -2, 16));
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
        web.loadUrl(base + "/?k=" + Uri.encode(pin));
    }

    void disconnect() {
        prefs.edit().clear().apply();
        base = null;
        pin = null;
        CookieManager.getInstance().removeAllCookies(null);
        showConnect("");
    }

    // ------------------------------------------------------------ pairing
    void scan() {
        IntentIntegrator i = new IntentIntegrator(this);
        i.setDesiredBarcodeFormats(IntentIntegrator.QR_CODE);
        i.setPrompt(s("Scan the QR code on your PC", "کد QR روی کامپیوتر را اسکن کنید"));
        i.setBeepEnabled(false);
        i.setOrientationLocked(false);
        i.initiateScan();
    }

    void pair(String text) {
        try {
            Uri u = Uri.parse(text.trim());
            String k = u.getQueryParameter("k");
            if (!"http".equals(u.getScheme()) || u.getHost() == null || k == null) throw new Exception("bad");
            int port = u.getPort() < 0 ? 8765 : u.getPort();
            connect("http://" + u.getHost() + ":" + port, k);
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
        if (!a.contains(":")) a = a + ":8765";
        connect("http://" + a, p);
    }

    void connect(String b, String p) {
        base = b;
        pin = p;
        prefs.edit().putString("base", b).putString("pin", p).apply();
        openWeb();
    }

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

    // ------------------------------------------------------------ "Share to SharePou"
    void handle(Intent in) {
        String act = in == null ? null : in.getAction();
        if (Intent.ACTION_SEND.equals(act) || Intent.ACTION_SEND_MULTIPLE.equals(act)) {
            ArrayList<Uri> uris = new ArrayList<Uri>();
            if (Intent.ACTION_SEND.equals(act)) {
                Uri u = (Uri) in.getParcelableExtra(Intent.EXTRA_STREAM);
                if (u != null) uris.add(u);
            } else {
                ArrayList<Uri> l = in.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (l != null) uris.addAll(l);
            }
            setIntent(new Intent());
            if (uris.isEmpty()) {
                toast(s("Nothing to send", "چیزی برای ارسال نیست"));
            } else if (base == null) {
                showConnect(s("Connect to your PC first, then share again", "اول به کامپیوتر وصل شوید، بعد دوباره اشتراک بگذارید"));
                return;
            } else {
                sendFiles(uris);
                return;
            }
        }
        if (base != null) openWeb();
        else showConnect("");
    }

    void ui(final String text, final int pct) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                sendText.setText(text);
                sendBar.setProgress(pct);
            }
        });
    }

    void sendFiles(final ArrayList<Uri> uris) {
        connectView.setVisibility(View.GONE);
        web.setVisibility(View.GONE);
        sendView.setVisibility(View.VISIBLE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        final String b = base;
        final String p = pin;
        new Thread(new Runnable() {
            @Override
            public void run() {
                int okc = 0;
                String err = null;
                boolean auth = false;
                for (int i = 0; i < uris.size(); i++) {
                    String name = queryName(uris.get(i));
                    String head = s("Sending ", "در حال ارسال ") + (i + 1) + "/" + uris.size() + "\n" + name;
                    ui(head, 0);
                    try {
                        upload(b, p, uris.get(i), name, head);
                        okc++;
                    } catch (AuthException e) {
                        auth = true;
                        err = s("The PIN is no longer valid. Scan the QR code again.", "رمز دیگر معتبر نیست. دوباره QR را اسکن کنید.");
                        break;
                    } catch (Exception e) {
                        err = s("Sending failed: ", "ارسال ناموفق بود: ") + e.getMessage();
                        break;
                    }
                }
                finishSend(okc, err, auth);
            }
        }).start();
    }

    void finishSend(final int okc, final String err, final boolean auth) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                if (auth) {
                    disconnect();
                    status.setText(err);
                    return;
                }
                if (okc > 0) toast(s("Sent " + okc + " file(s) to the PC", okc + " فایل به کامپیوتر ارسال شد"));
                if (err != null) toast(err);
                openWeb();
            }
        });
    }

    void upload(String b, String p, Uri uri, String name, String head) throws Exception {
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
            c.setRequestProperty("X-Pin", p);
            c.setRequestProperty("X-SP", "1");
            c.setRequestProperty("Content-Type", "application/octet-stream");
            OutputStream out = c.getOutputStream();
            byte[] buf = new byte[65536];
            long sent = 0, last = 0;
            int n;
            while ((n = in.read(buf)) != -1) {
                out.write(buf, 0, n);
                sent += n;
                long now = System.currentTimeMillis();
                if (now - last > 250 && size > 0) {
                    last = now;
                    ui(head, (int) (sent * 100 / size));
                }
            }
            out.flush();
            out.close();
            int code = c.getResponseCode();
            c.disconnect();
            if (code == 401 || code == 429) throw new AuthException();
            if (code != 200) throw new IOException("HTTP " + code);
            ui(head, 100);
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
}
