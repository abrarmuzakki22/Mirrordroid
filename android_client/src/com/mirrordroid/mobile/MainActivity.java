package com.mirrordroid.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.util.Base64;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class MainActivity extends Activity {
    private static final String PREFS_NAME = "mirrordroid_prefs";
    private static final String KEY_SAVED_LINK = "saved_permanent_link";
    private static final String KEY_SAVED_GLOBAL_LINK = "saved_global_https_link";
    private static final String KEY_DEVICE_ID = "mobile_device_id";
    private static final String KEY_GOOGLE_TOKEN = "saved_google_id_token";
    private static final String KEY_GOOGLE_REFRESH_TOKEN = "saved_google_refresh_token";
    private static final String KEY_GOOGLE_EMAIL = "saved_google_email";
    private static final String KEY_GOOGLE_NAME = "saved_google_name";
    private static final String KEY_COMPUTER_NAME = "saved_computer_name";
    private static final String KEY_SAVED_HOST_KEY = "saved_host_key";
    private static final String DEFAULT_DESKTOP_CLIENT_ID =
        "116836381370-5kfavh1tutd2vbqbsmoqfgsdtovpuuad.apps.googleusercontent.com";
    private static final String GOOGLE_CLIENT_SECRET =
        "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";
    private static final int DISCOVERY_UDP_PORT = 27189;
    private static final int REQ_MEDIA_PROJECTION = 27190;
    private static final int REQ_NOTIF_PERM = 27191;
    private static final String KEY_LAST_DESKTOP_IP = "last_desktop_cast_ip";

    private SharedPreferences prefs;
    private String mobileDeviceId;
    private String mobileDeviceName;
    private volatile String currentServerBaseUrl = "";
    private volatile String discoveredFallbackBaseUrl = "";
    private volatile String lastVerifiedReachableBase = "";
    private volatile boolean oauthFlowRunning = false;
    private volatile boolean failoverInProgress = false;

    private LinearLayout rootContainer;
    private ScrollView setupView;
    private LinearLayout streamContainer;
    private WebView webView;
    private EditText inputLink;
    private Button btnGlobalSaved;
    private TextView txtScanStatus;
    private TextView txtGoogleSetupStatus;
    private LinearLayout foundListLayout;
    private LinearLayout oslinkContainer;
    private EditText inputCastIp;
    private Button btnStartCast;
    private TextView txtCastStatus;
    private TextView txtAccStatus;
    private String pendingCastIp = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(Color.parseColor("#070B12"));

        prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        mobileDeviceId = prefs.getString(KEY_DEVICE_ID, "");
        if (mobileDeviceId == null || mobileDeviceId.isEmpty()) {
            mobileDeviceId = "ANDROID-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
            prefs.edit().putString(KEY_DEVICE_ID, mobileDeviceId).apply();
        }
        String mfg = Build.MANUFACTURER != null ? Build.MANUFACTURER.trim() : "";
        String mdl = Build.MODEL != null ? Build.MODEL.trim() : "Android";
        mobileDeviceName = mdl.toLowerCase().startsWith(mfg.toLowerCase()) ? mdl : (mfg + " " + mdl).trim();

        rootContainer = new LinearLayout(this);
        rootContainer.setOrientation(LinearLayout.VERTICAL);
        rootContainer.setBackgroundColor(Color.parseColor("#070B12"));
        setContentView(rootContainer);

        buildSetupView();
        buildStreamView();

        String savedLink = prefs.getString(KEY_SAVED_LINK, "").trim();
        String savedGlobal = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (savedGlobal.contains("test-publish")) {
            prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
            savedGlobal = "";
        }
        if (!savedLink.isEmpty()) {
            final String base = extractBaseUrl(savedLink);
            new Thread(() -> {
                int timeout = isPrivateLanBase(base) ? 1000 : 2500;
                if (!base.isEmpty() && isServerReachable(base, timeout)) {
                    lastVerifiedReachableBase = base;
                    runOnUiThread(() -> openStreamUrl(savedLink));
                    return;
                }
                String resolved = resolveRemoteCellularTarget(savedLink, base);
                if (!resolved.isEmpty()) {
                    runOnUiThread(() -> openStreamUrl(resolved));
                    return;
                }
                runOnUiThread(() -> {
                    showSetupScreen();
                    scanWifiServers();
                });
            }).start();
        } else {
            new Thread(() -> {
                String resolved = resolveRemoteCellularTarget("", "");
                if (!resolved.isEmpty()) {
                    runOnUiThread(() -> openStreamUrl(resolved));
                    return;
                }
                runOnUiThread(() -> {
                    showSetupScreen();
                    scanWifiServers();
                });
            }).start();
        }

        handleIncomingIntent(getIntent());
        if (!globalUrlReceiverRegistered) {
            try {
                IntentFilter filter = new IntentFilter("com.mirrordroid.SET_GLOBAL_URL");
                if (Build.VERSION.SDK_INT >= 33) {
                    registerReceiver(globalUrlReceiver, filter, Context.RECEIVER_EXPORTED);
                } else {
                    registerReceiver(globalUrlReceiver, filter);
                }
                globalUrlReceiverRegistered = true;
            } catch (Exception ignored) {
            }
        }
    }

    private boolean globalUrlReceiverRegistered = false;

    private final BroadcastReceiver globalUrlReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            handleIncomingIntent(intent);
        }
    };

    private void handleIncomingIntent(Intent intent) {
        if (intent == null) return;
        String gUrl = intent.getStringExtra("global_url");
        if (gUrl == null || gUrl.trim().isEmpty()) {
            Uri data = intent.getData();
            if (data != null && data.getQueryParameter("g") != null) {
                gUrl = data.getQueryParameter("g");
            }
        }
        String hostKey = intent.getStringExtra("host_key");
        String devId = intent.getStringExtra("device_id");
        String compName = intent.getStringExtra("computer_name");
        SharedPreferences.Editor ed = prefs.edit();
        boolean changed = false;

        if (hostKey != null && hostKey.trim().startsWith("hostkey_")) {
            ed.putString(KEY_SAVED_HOST_KEY, hostKey.trim());
            changed = true;
        }
        if (compName != null && !compName.trim().isEmpty()) {
            ed.putString(KEY_COMPUTER_NAME, compName.trim());
            changed = true;
        }
        if (gUrl != null && !gUrl.trim().isEmpty()) {
            String cleanG = extractBaseUrl(gUrl.trim());
            if (!cleanG.isEmpty() && !cleanG.contains("test-publish")) {
                ed.putString(KEY_SAVED_GLOBAL_LINK, cleanG);
                if (hostKey != null && hostKey.trim().startsWith("hostkey_")) {
                    String cleanDev = (devId != null && !devId.trim().isEmpty()) ? devId.trim() : "LAPTOP";
                    ed.putString(KEY_SAVED_LINK, cleanG + "/c/" + cleanDev + "#k=" + hostKey.trim());
                }
                changed = true;
                ed.apply();
                runOnUiThread(() -> {
                    Toast.makeText(this, "Link Global & HostKey Disinkronkan: " + cleanG, Toast.LENGTH_SHORT).show();
                    if (inputLink != null && (inputLink.getText().toString().isEmpty() || isPrivateLanBase(inputLink.getText().toString()))) {
                        inputLink.setText(prefs.getString(KEY_SAVED_LINK, cleanG));
                    }
                    showSetupScreen();
                });
                return;
            }
        }
        if (changed) {
            ed.apply();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent);
        updateGoogleSetupLabel();
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics()
        ));
    }

    private GradientDrawable cardBg(String fillHex, String strokeHex, int radiusDp) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(fillHex));
        gd.setStroke(dp(1), Color.parseColor(strokeHex));
        gd.setCornerRadius(dp(radiusDp));
        return gd;
    }

    private View createAppLogoView(int sizeDp) {
        final int px = dp(sizeDp);
        ImageView img = new ImageView(this);
        try {
            img.setImageDrawable(getApplicationInfo().loadIcon(getPackageManager()));
        } catch (Exception ignored) {
        }
        img.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(px, px);
        lp.setMargins(0, 0, 0, dp(10));
        img.setLayoutParams(lp);
        return img;
    }

    private void buildSetupView() {
        setupView = new ScrollView(this);
        setupView.setFillViewport(true);

        LinearLayout inner = new LinearLayout(this);
        inner.setOrientation(LinearLayout.VERTICAL);
        inner.setPadding(dp(16), dp(20), dp(16), dp(24));
        inner.setGravity(Gravity.CENTER_HORIZONTAL);

        inner.addView(createAppLogoView(56));

        TextView title = new TextView(this);
        title.setText("MirrorDroid Mobile");
        title.setTextSize(22);
        title.setTypeface(null, Typeface.BOLD);
        title.setTextColor(Color.parseColor("#F0F6FC"));
        title.setGravity(Gravity.CENTER);
        inner.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("Transmisi & Kontrol Layar Laptop secara Real-Time (OSLink Architecture)");
        subtitle.setTextSize(12);
        subtitle.setTextColor(Color.parseColor("#94A3B8"));
        subtitle.setGravity(Gravity.CENTER);
        subtitle.setPadding(0, dp(4), 0, dp(14));
        inner.addView(subtitle);

        // 1. Google Account Profile Header Card (OSLink Style)
        LinearLayout profileCard = new LinearLayout(this);
        profileCard.setOrientation(LinearLayout.HORIZONTAL);
        profileCard.setGravity(Gravity.CENTER_VERTICAL);
        profileCard.setBackground(cardBg("#0E1525", "#1E2D4A", 18));
        profileCard.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams profLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        profLp.setMargins(0, 0, 0, dp(14));
        profileCard.setLayoutParams(profLp);

        String googleEmail = prefs.getString(KEY_GOOGLE_EMAIL, "");
        String googleName = prefs.getString(KEY_GOOGLE_NAME, "");
        if (googleName.isEmpty()) {
            googleName = googleEmail.isEmpty() ? "Pengguna Google" : (googleEmail.contains("@") ? googleEmail.split("@")[0] : googleEmail);
        }
        boolean hasGoogle = hasSavedGoogleAuth();

        TextView avatarCircle = new TextView(this);
        String initialLetter = (googleName.isEmpty() ? "A" : googleName.substring(0, 1).toUpperCase());
        avatarCircle.setText(hasGoogle ? initialLetter : "G");
        avatarCircle.setTextSize(18);
        avatarCircle.setTypeface(null, Typeface.BOLD);
        avatarCircle.setTextColor(Color.WHITE);
        avatarCircle.setGravity(Gravity.CENTER);
        avatarCircle.setBackground(cardBg(hasGoogle ? "#8B5CF6" : "#1E293B", hasGoogle ? "#A78BFA" : "#334155", 22));
        LinearLayout.LayoutParams avLp = new LinearLayout.LayoutParams(dp(44), dp(44));
        avatarCircle.setLayoutParams(avLp);
        profileCard.addView(avatarCircle);

        LinearLayout profCol = new LinearLayout(this);
        profCol.setOrientation(LinearLayout.VERTICAL);
        profCol.setPadding(dp(12), 0, dp(10), 0);
        LinearLayout.LayoutParams pcolLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        profCol.setLayoutParams(pcolLp);

        TextView txtProfName = new TextView(this);
        txtProfName.setText(hasGoogle ? googleName : "Belum Login Google");
        txtProfName.setTextSize(15);
        txtProfName.setTypeface(null, Typeface.BOLD);
        txtProfName.setTextColor(Color.parseColor("#F0F6FC"));
        profCol.addView(txtProfName);

        TextView txtProfSub = new TextView(this);
        if (hasGoogle) {
            txtProfSub.setText(googleEmail.isEmpty() ? "● Akun Google Aktif (Siap Akses 4G)" : googleEmail);
            txtProfSub.setTextColor(Color.parseColor("#34D399"));
        } else {
            txtProfSub.setText("Login Google untuk akses otomatis di luar Wi-Fi");
            txtProfSub.setTextColor(Color.parseColor("#94A3B8"));
        }
        txtProfSub.setTextSize(11.5f);
        profCol.addView(txtProfSub);
        profileCard.addView(profCol);

        Button btnAuthAction = new Button(this);
        btnAuthAction.setAllCaps(false);
        btnAuthAction.setTextSize(12);
        btnAuthAction.setTypeface(null, Typeface.BOLD);
        if (hasGoogle) {
            btnAuthAction.setText("Keluar");
            btnAuthAction.setTextColor(Color.parseColor("#F87171"));
            btnAuthAction.setBackground(cardBg("#1F1618", "#7F1D1D", 12));
            btnAuthAction.setOnClickListener(v -> {
                prefs.edit()
                    .remove(KEY_GOOGLE_TOKEN)
                    .remove(KEY_GOOGLE_REFRESH_TOKEN)
                    .remove(KEY_GOOGLE_EMAIL)
                    .remove(KEY_GOOGLE_NAME)
                    .apply();
                Toast.makeText(this, "Berhasil logout dari Akun Google", Toast.LENGTH_SHORT).show();
                showSetupScreen();
            });
        } else {
            btnAuthAction.setText("Login Google");
            btnAuthAction.setTextColor(Color.WHITE);
            btnAuthAction.setBackground(cardBg("#0284C7", "#00B4D8", 12));
            btnAuthAction.setOnClickListener(v -> startGoogleLoginFlow());
        }
        btnAuthAction.setPadding(dp(10), dp(6), dp(10), dp(6));
        profileCard.addView(btnAuthAction);
        inner.addView(profileCard);

        // 2. OSLink "My Devices" Section: Computer Connected Card
        addPhoneToLaptopCastCard(inner);

        TextView lblCompSection = new TextView(this);
        lblCompSection.setText("Komputer Terhubung (Computer connected)");
        lblCompSection.setTextSize(13);
        lblCompSection.setTypeface(null, Typeface.BOLD);
        lblCompSection.setTextColor(Color.parseColor("#F0F6FC"));
        lblCompSection.setPadding(dp(4), dp(4), 0, dp(6));
        LinearLayout.LayoutParams sec1Lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lblCompSection.setLayoutParams(sec1Lp);
        inner.addView(lblCompSection);

        LinearLayout compCard = new LinearLayout(this);
        compCard.setOrientation(LinearLayout.VERTICAL);
        compCard.setBackground(cardBg("#0E1525", "#1E2D4A", 20));
        compCard.setPadding(dp(16), dp(14), dp(16), dp(14));
        LinearLayout.LayoutParams ccLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        ccLp.setMargins(0, 0, 0, dp(14));
        compCard.setLayoutParams(ccLp);

        LinearLayout compHeaderRow = new LinearLayout(this);
        compHeaderRow.setOrientation(LinearLayout.HORIZONTAL);
        compHeaderRow.setGravity(Gravity.CENTER_VERTICAL);

        TextView compIcon = new TextView(this);
        compIcon.setText("🖥️");
        compIcon.setTextSize(26);
        compIcon.setPadding(0, 0, dp(10), 0);
        compHeaderRow.addView(compIcon);

        LinearLayout compNameCol = new LinearLayout(this);
        compNameCol.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams cnLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        compNameCol.setLayoutParams(cnLp);

        String compName = prefs.getString(KEY_COMPUTER_NAME, "DESKTOP-06ME0BL");
        TextView txtCompName = new TextView(this);
        txtCompName.setText(compName);
        txtCompName.setTextSize(15.5f);
        txtCompName.setTypeface(null, Typeface.BOLD);
        txtCompName.setTextColor(Color.parseColor("#F0F6FC"));
        compNameCol.addView(txtCompName);

        TextView txtCompSub = new TextView(this);
        String savedGlobal = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (savedGlobal.contains("test-publish")) {
            prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
            savedGlobal = "";
        }
        String savedLan = prefs.getString(KEY_SAVED_LINK, "").trim();
        String savedHk = getSavedHostKey();
        if (!savedHk.isEmpty() || hasSavedGoogleAuth()) {
            txtCompSub.setText("● Siap Terhubung Otomatis (Wi-Fi & Kuota 4G)");
            txtCompSub.setTextColor(Color.parseColor("#34D399"));
        } else if (!savedGlobal.isEmpty() || !savedLan.isEmpty()) {
            txtCompSub.setText("● Tautan Tersimpan (Gunakan Kode 6-Digit / Scan QR untuk 4G Otomatis)");
            txtCompSub.setTextColor(Color.parseColor("#38BDF8"));
        } else {
            txtCompSub.setText("○ Belum Tertaut 4G (Scan QR, Kode 6-Digit, atau Hubungkan Wi-Fi/USB 1x)");
            txtCompSub.setTextColor(Color.parseColor("#FBBF24"));
        }
        txtCompSub.setTextSize(11);
        compNameCol.addView(txtCompSub);
        compHeaderRow.addView(compNameCol);

        TextView compBadge = new TextView(this);
        compBadge.setText("Current");
        compBadge.setTextSize(10.5f);
        compBadge.setTypeface(null, Typeface.BOLD);
        compBadge.setTextColor(Color.parseColor("#070B12"));
        compBadge.setBackground(cardBg("#FBBF24", "#F59E0B", 8));
        compBadge.setPadding(dp(8), dp(3), dp(8), dp(3));
        compHeaderRow.addView(compBadge);
        compCard.addView(compHeaderRow);

        Button btnConnectComp = new Button(this);
        btnConnectComp.setText("✦ Sambungkan ke " + compName);
        btnConnectComp.setAllCaps(false);
        btnConnectComp.setTextColor(Color.WHITE);
        btnConnectComp.setTypeface(null, Typeface.BOLD);
        btnConnectComp.setTextSize(13.5f);
        btnConnectComp.setBackground(cardBg("#059669", "#10B981", 14));
        btnConnectComp.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams btncLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        btncLp.setMargins(0, dp(12), 0, 0);
        btnConnectComp.setLayoutParams(btncLp);
        btnConnectComp.setOnClickListener(v -> {
            btnConnectComp.setEnabled(false);
            btnConnectComp.setText("⏳ Menghubungkan...");
            new Thread(() -> {
                String target = "";
                String savedL = prefs.getString(KEY_SAVED_LINK, "").trim();
                String savedG = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
                if (savedG.contains("test-publish")) {
                    prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
                    savedG = "";
                }
                String gEmail = prefs.getString(KEY_GOOGLE_EMAIL, "");

                String savedBaseL = extractBaseUrl(savedL);
                // 1. Priority 1: Check local Wi-Fi LAN IP (0 ping, 60 FPS ultra low latency)
                if (!savedBaseL.isEmpty() && isServerReachable(savedBaseL, 800)) {
                    target = savedL;
                } else {
                    // 2. Priority 2: Cellular/Global route via Saved Global, HostKey Rendezvous, or Google Rendezvous
                    target = resolveRemoteCellularTarget(savedL, isPrivateLanBase(extractBaseUrl(savedL)) ? extractBaseUrl(savedL) : "");

                    // 3. Priority 3: Fast UDP discovery on local Wi-Fi in case laptop IP changed
                    if (target.isEmpty()) {
                        Map<String, String> found = discoverServersSync(1000);
                        for (String cand : found.values()) {
                            String b = extractBaseUrl(cand);
                            if (!b.isEmpty() && isServerReachable(b, 800)) {
                                target = cand;
                                prefs.edit().putString(KEY_SAVED_LINK, b).apply();
                                break;
                            }
                        }
                    }

                    // 4. Priority 4: Fallback to input text link if entered
                    if (target.isEmpty() && inputLink != null && !inputLink.getText().toString().trim().isEmpty()) {
                        String manual = normalizeConnectUrl(inputLink.getText().toString().trim());
                        if (isServerReachable(extractBaseUrl(manual), 2000)) {
                            target = manual;
                        }
                    }
                }

                final String finalTarget = target;
                runOnUiThread(() -> {
                    btnConnectComp.setEnabled(true);
                    btnConnectComp.setText("✦ Sambungkan ke " + compName);
                    if (finalTarget.isEmpty()) {
                        boolean hasCloudKey = !getSavedHostKey().isEmpty() || !prefs.getString(KEY_GOOGLE_EMAIL, "").isEmpty();
                        String msg = hasCloudKey
                            ? "Komputer " + compName + " belum online atau belum aktif Internet-nya. Pastikan MirrorDroid di laptop menyala."
                            : "HP ini belum tertaut ke " + compName + " untuk kuota 4G. Masukkan Kode 6-Digit dari laptop atau tempel link QR #k=.";
                        Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
                        if (inputLink != null) inputLink.requestFocus();
                        return;
                    }
                    if (inputLink != null) {
                        inputLink.setText(finalTarget);
                    }
                    openStreamUrl(finalTarget);
                });
            }).start();
        });
        compCard.addView(btnConnectComp);
        inner.addView(compCard);

        // 2b. Instant 6-Digit PIN Connect Card (OSLink Bridge Code for 4G cellular & Wi-Fi)
        LinearLayout pinCard = new LinearLayout(this);
        pinCard.setOrientation(LinearLayout.VERTICAL);
        pinCard.setBackground(cardBg("#0E1525", "#1E2D4A", 18));
        pinCard.setPadding(dp(16), dp(12), dp(16), dp(12));
        LinearLayout.LayoutParams pinCardLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        pinCardLp.setMargins(0, 0, 0, dp(14));
        pinCard.setLayoutParams(pinCardLp);

        TextView lblPinTitle = new TextView(this);
        lblPinTitle.setText("Masuk Cepat via Kode 6 Digit (Tanpa Link)");
        lblPinTitle.setTextSize(13.5f);
        lblPinTitle.setTypeface(null, Typeface.BOLD);
        lblPinTitle.setTextColor(Color.parseColor("#F0F6FC"));
        pinCard.addView(lblPinTitle);

        TextView lblPinDesc = new TextView(this);
        lblPinDesc.setText("Klik 'Buat Kode Login HP' di laptop, lalu masukkan 6 digit di sini:");
        lblPinDesc.setTextSize(11);
        lblPinDesc.setTextColor(Color.parseColor("#94A3B8"));
        lblPinDesc.setPadding(0, dp(2), 0, dp(8));
        pinCard.addView(lblPinDesc);

        LinearLayout pinRow = new LinearLayout(this);
        pinRow.setOrientation(LinearLayout.HORIZONTAL);
        pinRow.setGravity(Gravity.CENTER_VERTICAL);

        EditText inputPin = new EditText(this);
        inputPin.setHint("123456");
        inputPin.setHintTextColor(Color.parseColor("#475569"));
        inputPin.setTextColor(Color.WHITE);
        inputPin.setTextSize(18);
        inputPin.setTypeface(null, Typeface.BOLD);
        inputPin.setGravity(Gravity.CENTER);
        inputPin.setInputType(InputType.TYPE_CLASS_NUMBER);
        inputPin.setFilters(new InputFilter[] { new InputFilter.LengthFilter(6) });
        inputPin.setBackground(cardBg("#070B12", "#334155", 10));
        inputPin.setPadding(dp(12), dp(10), dp(12), dp(10));
        LinearLayout.LayoutParams iplp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        iplp.setMargins(0, 0, dp(10), 0);
        inputPin.setLayoutParams(iplp);
        pinRow.addView(inputPin);

        Button btnSubmitPin = new Button(this);
        btnSubmitPin.setText("Masuk");
        btnSubmitPin.setAllCaps(false);
        btnSubmitPin.setTextSize(13);
        btnSubmitPin.setTypeface(null, Typeface.BOLD);
        btnSubmitPin.setTextColor(Color.WHITE);
        btnSubmitPin.setBackground(cardBg("#0284C7", "#00B4D8", 10));
        btnSubmitPin.setPadding(dp(18), dp(10), dp(18), dp(10));
        btnSubmitPin.setOnClickListener(v -> {
            String pin = inputPin.getText().toString().replaceAll("\\D", "").trim();
            if (pin.length() != 6) {
                Toast.makeText(this, "Masukkan tepat 6 digit kode dari laptop.", Toast.LENGTH_SHORT).show();
                return;
            }
            btnSubmitPin.setEnabled(false);
            btnSubmitPin.setText("Mencari...");
            new Thread(() -> {
                String cloudUrl = queryCloudRendezvousForPin(pin);
                runOnUiThread(() -> {
                    btnSubmitPin.setEnabled(true);
                    btnSubmitPin.setText("Masuk");
                    if (!cloudUrl.isEmpty()) {
                        prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, cloudUrl).apply();
                        Toast.makeText(this, "Komputer ditemukan! Menyambungkan...", Toast.LENGTH_SHORT).show();
                        openStreamUrl(cloudUrl + "/?pin=" + pin);
                    } else {
                        Toast.makeText(this, "Kode PIN tidak ditemukan atau kedaluwarsa. Pastikan laptop online.", Toast.LENGTH_LONG).show();
                    }
                });
            }).start();
        });
        pinRow.addView(btnSubmitPin);
        pinCard.addView(pinRow);
        inner.addView(pinCard);

        // 3. OSLink "My Devices" Section: Phone Connected Card
        TextView lblPhoneSection = new TextView(this);
        lblPhoneSection.setText("Smartphone Terhubung (Phone connected)");
        lblPhoneSection.setTextSize(13);
        lblPhoneSection.setTypeface(null, Typeface.BOLD);
        lblPhoneSection.setTextColor(Color.parseColor("#F0F6FC"));
        lblPhoneSection.setPadding(dp(4), dp(2), 0, dp(6));
        lblPhoneSection.setLayoutParams(sec1Lp);
        inner.addView(lblPhoneSection);

        LinearLayout phoneCard = new LinearLayout(this);
        phoneCard.setOrientation(LinearLayout.HORIZONTAL);
        phoneCard.setGravity(Gravity.CENTER_VERTICAL);
        phoneCard.setBackground(cardBg("#0E1525", "#1E2D4A", 18));
        phoneCard.setPadding(dp(16), dp(12), dp(16), dp(12));
        LinearLayout.LayoutParams pcLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        pcLp.setMargins(0, 0, 0, dp(14));
        phoneCard.setLayoutParams(pcLp);

        TextView phoneIcon = new TextView(this);
        phoneIcon.setText("📱");
        phoneIcon.setTextSize(24);
        phoneIcon.setPadding(0, 0, dp(10), 0);
        phoneCard.addView(phoneIcon);

        LinearLayout phoneCol = new LinearLayout(this);
        phoneCol.setOrientation(LinearLayout.VERTICAL);
        phoneCol.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        String displayPhoneName = mobileDeviceName;
        if (displayPhoneName.contains("X689B") || displayPhoneName.equalsIgnoreCase("X689B")) {
            displayPhoneName = "Infinix HOT 10S";
        }
        TextView txtPhoneName = new TextView(this);
        txtPhoneName.setText(displayPhoneName);
        txtPhoneName.setTextSize(14.5f);
        txtPhoneName.setTypeface(null, Typeface.BOLD);
        txtPhoneName.setTextColor(Color.parseColor("#F0F6FC"));
        phoneCol.addView(txtPhoneName);

        TextView txtPhoneSub = new TextView(this);
        txtPhoneSub.setText("ID: " + mobileDeviceId + " · MirrorDroid APK Client");
        txtPhoneSub.setTextSize(11);
        txtPhoneSub.setTextColor(Color.parseColor("#94A3B8"));
        phoneCol.addView(txtPhoneSub);
        phoneCard.addView(phoneCol);

        TextView phoneBadge = new TextView(this);
        phoneBadge.setText("Screen mirror");
        phoneBadge.setTextSize(10.5f);
        phoneBadge.setTypeface(null, Typeface.BOLD);
        phoneBadge.setTextColor(Color.parseColor("#00F29B"));
        phoneBadge.setBackground(cardBg("#09151B", "#10B981", 8));
        phoneBadge.setPadding(dp(8), dp(3), dp(8), dp(3));
        phoneCard.addView(phoneBadge);
        inner.addView(phoneCard);

        // 4. Bottom Sleep Mode Warning Strip (Matching OSLink)
        LinearLayout sleepWarning = new LinearLayout(this);
        sleepWarning.setOrientation(LinearLayout.HORIZONTAL);
        sleepWarning.setGravity(Gravity.CENTER_VERTICAL);
        sleepWarning.setBackground(cardBg("#1A170B", "#F59E0B", 14));
        sleepWarning.setPadding(dp(14), dp(10), dp(14), dp(10));
        LinearLayout.LayoutParams swLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        swLp.setMargins(0, 0, 0, dp(16));
        sleepWarning.setLayoutParams(swLp);

        TextView txtWarn = new TextView(this);
        txtWarn.setText("⚠ Sleep mode will interrupt remote control. Pastikan laptop tetap aktif atau jalankan di background.");
        txtWarn.setTextSize(11.5f);
        txtWarn.setTextColor(Color.parseColor("#FCD34D"));
        sleepWarning.addView(txtWarn);
        inner.addView(sleepWarning);

        // 5. Manual Route Setup & Scan Section (Collapsible / Card)
        LinearLayout manualCard = new LinearLayout(this);
        manualCard.setOrientation(LinearLayout.VERTICAL);
        manualCard.setBackground(cardBg("#0E1525", "#1E2D4A", 20));
        manualCard.setPadding(dp(16), dp(16), dp(16), dp(16));
        manualCard.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView lblManual = new TextView(this);
        lblManual.setText("PENGATURAN JALUR & LINK PERMANEN");
        lblManual.setTextSize(11);
        lblManual.setTypeface(null, Typeface.BOLD);
        lblManual.setTextColor(Color.parseColor("#00D2FF"));
        manualCard.addView(lblManual);

        inputLink = new EditText(this);
        inputLink.setHint("https://... atau http://192.168.1.x:8080/c/LAPTOP");
        inputLink.setHintTextColor(Color.parseColor("#64748B"));
        inputLink.setTextColor(Color.parseColor("#F0F6FC"));
        inputLink.setTextSize(13.5f);
        inputLink.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        inputLink.setBackground(cardBg("#080D17", "#233554", 12));
        inputLink.setPadding(dp(12), dp(10), dp(12), dp(10));
        String existing = prefs.getString(KEY_SAVED_LINK, "");
        if (existing != null && !existing.isEmpty()) {
            inputLink.setText(existing);
        }
        LinearLayout.LayoutParams inpLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        inpLp.setMargins(0, dp(6), 0, dp(10));
        inputLink.setLayoutParams(inpLp);
        manualCard.addView(inputLink);

        LinearLayout rowBtns = new LinearLayout(this);
        rowBtns.setOrientation(LinearLayout.HORIZONTAL);

        Button btnSaveManual = new Button(this);
        btnSaveManual.setText("✔ Simpan Link");
        btnSaveManual.setAllCaps(false);
        btnSaveManual.setTextColor(Color.WHITE);
        btnSaveManual.setTextSize(12.5f);
        btnSaveManual.setTypeface(null, Typeface.BOLD);
        btnSaveManual.setBackground(cardBg("#0284C7", "#00B4D8", 12));
        btnSaveManual.setPadding(dp(12), dp(10), dp(12), dp(10));
        LinearLayout.LayoutParams btn1Lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        btn1Lp.setMargins(0, 0, dp(4), 0);
        btnSaveManual.setLayoutParams(btn1Lp);
        btnSaveManual.setOnClickListener(v -> {
            String raw = normalizeConnectUrl(inputLink.getText().toString());
            if (raw.isEmpty()) {
                Toast.makeText(this, "Masukkan link komputer terlebih dahulu", Toast.LENGTH_SHORT).show();
                return;
            }
            inputLink.setText(raw);
            prefs.edit().putString(KEY_SAVED_LINK, raw).apply();
            if (raw.startsWith("https://")) {
                String gBase = extractBaseUrl(raw);
                if (!gBase.isEmpty()) {
                    prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, gBase).apply();
                }
            }
            Toast.makeText(this, "Link tersimpan!", Toast.LENGTH_SHORT).show();
            openStreamUrl(raw);
        });
        rowBtns.addView(btnSaveManual);

        Button btnScan = new Button(this);
        btnScan.setText("↻ Scan Wi-Fi");
        btnScan.setAllCaps(false);
        btnScan.setTextColor(Color.parseColor("#38BDF8"));
        btnScan.setTextSize(12.5f);
        btnScan.setBackground(cardBg("#141E33", "#233554", 12));
        btnScan.setPadding(dp(12), dp(10), dp(12), dp(10));
        LinearLayout.LayoutParams btn2Lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        btn2Lp.setMargins(dp(4), 0, 0, 0);
        btnScan.setLayoutParams(btn2Lp);
        btnScan.setOnClickListener(v -> scanWifiServers());
        rowBtns.addView(btnScan);
        manualCard.addView(rowBtns);

        // Global 4G Quick Connect button if active global link is known
        String currentSavedGlobal = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (!currentSavedGlobal.isEmpty() && !currentSavedGlobal.contains("test-publish")) {
            Button btnGlobalDirect = new Button(this);
            btnGlobalDirect.setText("🌐 Hubungkan via Link Global 4G\n(" + currentSavedGlobal + ")");
            btnGlobalDirect.setAllCaps(false);
            btnGlobalDirect.setTextColor(Color.WHITE);
            btnGlobalDirect.setTextSize(12);
            btnGlobalDirect.setTypeface(null, Typeface.BOLD);
            btnGlobalDirect.setBackground(cardBg("#065F46", "#10B981", 12));
            btnGlobalDirect.setPadding(dp(12), dp(8), dp(12), dp(8));
            LinearLayout.LayoutParams gdLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            gdLp.setMargins(0, dp(8), 0, 0);
            btnGlobalDirect.setLayoutParams(gdLp);
            btnGlobalDirect.setOnClickListener(v -> openStreamUrl(currentSavedGlobal));
            manualCard.addView(btnGlobalDirect);
        }

        // Firebase RTDB Cloud Bridge setup button
        Button btnFirebaseSetup = new Button(this);
        String fbCurrent = prefs.getString("key_firebase_url", "").trim();
        btnFirebaseSetup.setText(fbCurrent.isEmpty() ? "☁ Atur Server Jembatan Google Firebase (Gratis)" : "☁ Firebase RTDB Aktif: " + fbCurrent);
        btnFirebaseSetup.setAllCaps(false);
        btnFirebaseSetup.setTextColor(Color.parseColor("#38BDF8"));
        btnFirebaseSetup.setTextSize(11.5f);
        btnFirebaseSetup.setBackground(cardBg("#0F172A", "#1E293B", 10));
        btnFirebaseSetup.setPadding(dp(10), dp(7), dp(10), dp(7));
        LinearLayout.LayoutParams fbLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        fbLp.setMargins(0, dp(8), 0, 0);
        btnFirebaseSetup.setLayoutParams(fbLp);
        btnFirebaseSetup.setOnClickListener(v -> {
            AlertDialog.Builder builder = new AlertDialog.Builder(this);
            builder.setTitle("Server Google Firebase (100% Gratis)");
            builder.setMessage("Google Firebase Realtime Database adalah server resmi dari Google (Spark Plan) untuk menjembatani HP & Laptop secara otomatis di kuota 4G.\n\nCara buat:\n1. Buka console.firebase.google.com\n2. Buat Realtime Database (Pilih 'Mode Pengujian / Test Mode')\n3. Masukkan URL database di bawah:");
            final EditText fbInput = new EditText(this);
            fbInput.setHint("https://<project-id>-default-rtdb.firebaseio.com");
            fbInput.setText(prefs.getString("key_firebase_url", ""));
            fbInput.setTextColor(Color.WHITE);
            fbInput.setBackground(cardBg("#0B111E", "#334155", 10));
            fbInput.setPadding(dp(12), dp(10), dp(12), dp(10));
            LinearLayout wrap = new LinearLayout(this);
            wrap.setOrientation(LinearLayout.VERTICAL);
            wrap.setPadding(dp(20), dp(10), dp(20), dp(10));
            wrap.addView(fbInput);
            builder.setView(wrap);
            builder.setPositiveButton("Simpan", (dlg, which) -> {
                String val = fbInput.getText().toString().trim().replaceAll("/+$", "");
                prefs.edit().putString("key_firebase_url", val).apply();
                Toast.makeText(this, val.isEmpty() ? "Firebase dihapus" : "Firebase tersimpan!", Toast.LENGTH_SHORT).show();
                showSetupScreen();
            });
            builder.setNegativeButton("Batal", null);
            builder.show();
        });
        manualCard.addView(btnFirebaseSetup);

        txtScanStatus = new TextView(this);
        txtScanStatus.setText("Siap memindai komputer di Wi-Fi...");
        txtScanStatus.setTextSize(11.5f);
        txtScanStatus.setTextColor(Color.parseColor("#8B949E"));
        txtScanStatus.setPadding(0, dp(10), 0, dp(4));
        manualCard.addView(txtScanStatus);

        foundListLayout = new LinearLayout(this);
        foundListLayout.setOrientation(LinearLayout.VERTICAL);
        manualCard.addView(foundListLayout);

        inner.addView(manualCard);
        setupView.addView(inner);
    }

    private void buildStreamView() {
        streamContainer = new LinearLayout(this);
        streamContainer.setOrientation(LinearLayout.VERTICAL);

        webView = new WebView(this);
        webView.setBackgroundColor(Color.BLACK);
        webView.setLayerType(View.LAYER_TYPE_HARDWARE, null);
        webView.setFocusable(true);
        webView.setFocusableInTouchMode(true);

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        ws.setBuiltInZoomControls(false);
        ws.setCacheMode(WebSettings.LOAD_NO_CACHE);
        webView.clearCache(true);

        webView.addJavascriptInterface(new MobileBridge(), "MirrorDroidApp");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && !request.isForMainFrame()) {
                    return;
                }
                String url = request != null && request.getUrl() != null ? request.getUrl().toString() : "";
                handleMainFrameLoadFailure(url);
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, android.webkit.WebResourceResponse errorResponse) {
                if (request != null && !request.isForMainFrame()) {
                    return;
                }
                int code = errorResponse != null ? errorResponse.getStatusCode() : 0;
                if (code >= 500 || code == 404 || code == 403 || code == 429) {
                    String url = request != null && request.getUrl() != null ? request.getUrl().toString() : "";
                    handleMainFrameLoadFailure(url);
                }
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> request.grant(request.getResources()));
            }

            @Override
            public Bitmap getDefaultVideoPoster() {
                // Return a 1x1 transparent pixel so Android WebView never draws the default grey play button poster
                return Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888);
            }
        });

        streamContainer.addView(webView, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private void updateGoogleSetupLabel() {
        if (prefs == null) return;
        if (btnGlobalSaved != null) {
            String savedGlobal = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (savedGlobal.contains("test-publish")) {
            prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
            savedGlobal = "";
        }
            if (!savedGlobal.isEmpty()) {
                btnGlobalSaved.setText("🌐 Hubungkan via Global HTTPS Tersimpan\n" + savedGlobal);
                btnGlobalSaved.setVisibility(View.VISIBLE);
            } else {
                btnGlobalSaved.setVisibility(View.GONE);
            }
        }
        if (txtGoogleSetupStatus == null) return;
        String email = prefs.getString(KEY_GOOGLE_EMAIL, "");
        String tok = prefs.getString(KEY_GOOGLE_TOKEN, "");
        String rtok = prefs.getString(KEY_GOOGLE_REFRESH_TOKEN, "");
        if ((tok != null && !tok.isEmpty()) || (rtok != null && !rtok.isEmpty())) {
            String who = (email != null && !email.isEmpty()) ? email : "Tersimpan";
            txtGoogleSetupStatus.setText("✓ Akun Google aktif: " + who + " (langsung terhubung tanpa konfirmasi 2x)");
            txtGoogleSetupStatus.setTextColor(Color.parseColor("#3FB950"));
        } else {
            txtGoogleSetupStatus.setText("Tips: Login Google agar terhubung ke komputer tanpa perlu konfirmasi 2x.");
            txtGoogleSetupStatus.setTextColor(Color.parseColor("#8B949E"));
        }
    }

    private void showSetupScreen() {
        setLandscapeMode(false);
        buildSetupView();
        rootContainer.removeAllViews();
        rootContainer.addView(setupView, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private String normalizeConnectUrl(String rawUrl) {
        if (rawUrl == null) return "";
        String cleaned = rawUrl.trim();
        if (cleaned.isEmpty()) return "";
        if (cleaned.startsWith("http://") || cleaned.startsWith("https://")) {
            return cleaned;
        }
        String hostPart = cleaned.split("[/:?#]", 2)[0].toLowerCase();
        boolean isLocalNumericOrHost = hostPart.equals("localhost")
            || hostPart.matches("^\\d{1,3}(\\.\\d{1,3}){3}$");
        return (isLocalNumericOrHost ? "http://" : "https://") + cleaned;
    }

    private String extractBaseUrl(String rawUrl) {
        String cleaned = normalizeConnectUrl(rawUrl);
        if (cleaned.isEmpty()) return "";
        try {
            URL u = new URL(cleaned);
            return u.getProtocol() + "://" + u.getAuthority();
        } catch (Exception e) {
            return "";
        }
    }

    private boolean isPrivateLanBase(String baseUrl) {
        if (baseUrl == null || baseUrl.isEmpty()) return false;
        try {
            String host = new URL(baseUrl).getHost();
            if (host == null) return false;
            host = host.toLowerCase();
            if ("localhost".equals(host) || host.startsWith("127.") || host.startsWith("192.168.") || host.startsWith("10.")) {
                return true;
            }
            if (host.startsWith("172.")) {
                String[] octets = host.split("\\.");
                if (octets.length >= 2) {
                    int second = Integer.parseInt(octets[1]);
                    return second >= 16 && second <= 31;
                }
            }
        } catch (Exception ignored) {
        }
        return false;
    }

    private String extractQueryParam(String rawUrl, String key) {
        if (rawUrl == null || key == null) return "";
        try {
            Matcher m = Pattern.compile("(?:[?&#])" + Pattern.quote(key) + "=([^&#]+)").matcher(rawUrl);
            if (m.find()) {
                return URLDecoder.decode(m.group(1), "UTF-8").trim();
            }
        } catch (Exception ignored) {
        }
        return "";
    }

    private String rewriteTargetToBase(String targetUrl, String newBase) {
        if (newBase == null || newBase.isEmpty()) return targetUrl;
        String cleanNewBase = newBase.replaceAll("/+$", "");
        try {
            URL oldUrl = new URL(targetUrl);
            String pathAndQuery = (oldUrl.getPath() != null && !oldUrl.getPath().isEmpty() ? oldUrl.getPath() : "/");
            if (oldUrl.getQuery() != null && !oldUrl.getQuery().isEmpty()) {
                pathAndQuery += "?" + oldUrl.getQuery();
            }
            if (oldUrl.getRef() != null && !oldUrl.getRef().isEmpty()) {
                pathAndQuery += "#" + oldUrl.getRef();
            }
            return cleanNewBase + pathAndQuery;
        } catch (Exception ignored) {
            return cleanNewBase + "/";
        }
    }

    private List<String> collectCandidateBaseUrls(String preferredBaseUrl) {
        Set<String> seen = new LinkedHashSet<>();
        String[] rawCandidates = new String[] {
            preferredBaseUrl,
            currentServerBaseUrl,
            inputLink != null ? inputLink.getText().toString() : "",
            prefs != null ? prefs.getString(KEY_SAVED_GLOBAL_LINK, "") : "",
            prefs != null ? prefs.getString(KEY_SAVED_LINK, "") : "",
            discoveredFallbackBaseUrl
        };
        for (String cand : rawCandidates) {
            String base = extractBaseUrl(cand);
            if (!base.isEmpty()) {
                seen.add(base);
            }
        }
        return new ArrayList<>(seen);
    }

    private String resolveReachableServerBase(String preferredBaseUrl) {
        List<String> candidates = collectCandidateBaseUrls(preferredBaseUrl);
        if (!candidates.isEmpty()) {
            int count = candidates.size();
            final boolean[] reachable = new boolean[count];
            ExecutorService pool = Executors.newFixedThreadPool(Math.min(count, 4));
            CountDownLatch latch = new CountDownLatch(count);
            for (int i = 0; i < count; i++) {
                final int idx = i;
                final String base = candidates.get(i);
                final int timeout = isPrivateLanBase(base) ? 1100 : 2800;
                pool.submit(() -> {
                    try {
                        reachable[idx] = isServerReachable(base, timeout);
                    } finally {
                        latch.countDown();
                    }
                });
            }
            try {
                latch.await(3100, TimeUnit.MILLISECONDS);
            } catch (InterruptedException ignored) {
            } finally {
                pool.shutdownNow();
            }
            for (int i = 0; i < count; i++) {
                if (reachable[i]) {
                    return candidates.get(i);
                }
            }
        }

        // Automatic 4G cellular cloud rendezvous discovery for Google account
        String googleEmail = prefs.getString(KEY_GOOGLE_EMAIL, "");
        if (!googleEmail.isEmpty()) {
            String cloudUrl = queryCloudRendezvousForGoogleUser(googleEmail);
            if (!cloudUrl.isEmpty() && isServerReachable(cloudUrl, 3000)) {
                prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, cloudUrl).apply();
                return cloudUrl;
            }
        }

        // Last resort: live UDP Wi-Fi scan if no saved link responded
        Map<String, String> found = discoverServersSync(1200);
        for (String url : found.values()) {
            String b = extractBaseUrl(url);
            if (!b.isEmpty() && isServerReachable(b, 1200)) {
                return b;
            }
        }
        return "";
    }

    private String sha256HexPrefix(String input, int prefixLen) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : digest) {
                sb.append(String.format("%02x", b));
            }
            return sb.substring(0, Math.min(prefixLen, sb.length()));
        } catch (Exception e) {
            return "";
        }
    }

    private String getSavedHostKey() {
        String hk = prefs.getString(KEY_SAVED_HOST_KEY, "").trim();
        if (!hk.isEmpty()) return hk;
        hk = extractQueryParam(prefs.getString(KEY_SAVED_LINK, ""), "k");
        if (!hk.isEmpty()) {
            prefs.edit().putString(KEY_SAVED_HOST_KEY, hk).apply();
        }
        return hk;
    }

    private String resolveRemoteCellularTarget(String templateUrl, String excludeBase) {
        String savedG = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (savedG.contains("test-publish")) {
            prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
            savedG = "";
        }
        String resolvedBase = "";
        if (!savedG.isEmpty() && !savedG.equals(excludeBase) && isServerReachable(savedG, 2600)) {
            resolvedBase = savedG;
        }
        if (resolvedBase.isEmpty()) {
            String hk = getSavedHostKey();
            if (!hk.isEmpty()) {
                String hkUrl = queryCloudRendezvousForHostKey(hk);
                if (!hkUrl.isEmpty() && !hkUrl.equals(excludeBase)) {
                    resolvedBase = hkUrl;
                }
            }
        }
        if (resolvedBase.isEmpty()) {
            String gEmail = prefs.getString(KEY_GOOGLE_EMAIL, "");
            if (!gEmail.isEmpty()) {
                String cloudUrl = queryCloudRendezvousForGoogleUser(gEmail);
                if (!cloudUrl.isEmpty() && !cloudUrl.equals(excludeBase)) {
                    resolvedBase = cloudUrl;
                }
            }
        }
        if (resolvedBase.isEmpty()) return "";
        prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, resolvedBase).apply();
        lastVerifiedReachableBase = resolvedBase;
        if (templateUrl != null && (templateUrl.contains("/c/") || templateUrl.contains("k=hostkey_"))) {
            return rewriteTargetToBase(templateUrl, resolvedBase);
        }
        return resolvedBase + (hasSavedGoogleAuth() ? "/" : "/?quick=1");
    }

    private String queryCloudRendezvousByTopic(String topic, String fbSubPath) {
        if (topic == null || topic.trim().isEmpty()) return "";
        try {
            // 1. Google Firebase Realtime Database lookup (primary 100% free Google Cloud server)
            String fbBase = prefs.getString("key_firebase_url", "").trim().replaceAll("/+$", "");
            if (!fbBase.isEmpty() && fbSubPath != null && !fbSubPath.isEmpty()) {
                try {
                    String fbJson = httpGetText(fbBase + fbSubPath, 2500);
                    if (fbJson != null && fbJson.contains("globalUrl")) {
                        JSONObject obj = new JSONObject(fbJson);
                        if (!"offline".equalsIgnoreCase(obj.optString("status", "online"))) {
                            String gUrl = obj.optString("globalUrl", "").trim().replaceAll("/+$", "");
                            if (!gUrl.isEmpty() && !gUrl.contains("test-publish")
                                    && (gUrl.startsWith("https://") || gUrl.startsWith("http://"))
                                    && isServerReachable(gUrl, 2500)) {
                                return gUrl;
                            }
                        }
                    }
                } catch (Exception ignored) {
                }
            }

            // 2. Parallel cloud rendezvous query across all healthy ntfy mirrors
            final String[] ntfyBases = new String[] {
                "https://ntfy.adminforge.de",
                "https://ntfy.tedomum.fr",
                "https://ntfy.envs.net",
                "https://ntfy.sh"
            };
            String[] sinceWindows = new String[] { "2h", "all" };
            for (final String sinceWin : sinceWindows) {
                ExecutorService pool = Executors.newFixedThreadPool(ntfyBases.length);
                try {
                    List<Future<String>> futures = new ArrayList<>();
                    for (final String baseNtfy : ntfyBases) {
                        futures.add(pool.submit(() -> {
                            String rawJson = httpGetText(baseNtfy + "/" + topic + "/json?poll=1&since=" + sinceWin, 2800);
                            if (rawJson == null || !rawJson.contains("globalUrl")) return "";
                            String[] lines = rawJson.split("\\r?\\n");
                            long bestTs = -1;
                            String bestUrl = "";
                            for (int i = lines.length - 1; i >= 0; i--) {
                                String line = lines[i].trim();
                                if (!line.startsWith("{")) continue;
                                try {
                                    JSONObject rawObj = new JSONObject(line);
                                    String innerMsg = rawObj.optString("message", line);
                                    JSONObject obj = innerMsg.startsWith("{") ? new JSONObject(innerMsg) : rawObj;
                                    if ("offline".equalsIgnoreCase(obj.optString("status", "online"))) {
                                        long offTs = obj.optLong("updated", rawObj.optLong("time", 0));
                                        if (offTs > bestTs) {
                                            bestTs = offTs;
                                            bestUrl = "";
                                        }
                                        continue;
                                    }
                                    String gUrl = obj.optString("globalUrl", "").trim().replaceAll("/+$", "");
                                    long ts = obj.optLong("updated", rawObj.optLong("time", 0));
                                    if (!gUrl.isEmpty() && !gUrl.contains("test-publish")
                                            && (gUrl.startsWith("https://") || gUrl.startsWith("http://"))
                                            && ts >= bestTs) {
                                        bestTs = ts;
                                        bestUrl = gUrl;
                                    }
                                } catch (Exception ignored) {
                                }
                            }
                            return bestUrl;
                        }));
                    }

                    Set<String> candidates = new LinkedHashSet<>();
                    for (Future<String> fut : futures) {
                        try {
                            String found = fut.get(3200, TimeUnit.MILLISECONDS);
                            if (found != null && !found.isEmpty()) {
                                candidates.add(found);
                            }
                        } catch (Exception ignored) {
                        }
                    }
                    for (String cand : candidates) {
                        if (isServerReachable(cand, 3200)) {
                            return cand;
                        }
                        try {
                            Thread.sleep(1500);
                        } catch (InterruptedException ignored) {
                        }
                        if (isServerReachable(cand, 3200)) {
                            return cand;
                        }
                    }
                } finally {
                    pool.shutdownNow();
                }
            }
        } catch (Exception ignored) {
        }
        return "";
    }

    private String queryCloudRendezvousForGoogleUser(String email) {
        if (email == null || email.trim().isEmpty()) return "";
        String curSavedG = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (!curSavedG.isEmpty() && !curSavedG.contains("test-publish") && isServerReachable(curSavedG, 1800)) {
            return curSavedG;
        }
        String hash = sha256HexPrefix("mirrordroid_google_" + email.trim().toLowerCase(), 32);
        if (hash.isEmpty()) return "";
        String topic = "md_account_" + hash;
        return queryCloudRendezvousByTopic(topic, "/rendezvous/" + topic + ".json");
    }

    private String queryCloudRendezvousForHostKey(String hostKey) {
        if (hostKey == null || hostKey.trim().isEmpty()) return "";
        String hash = sha256HexPrefix("mirrordroid_hostkey_" + hostKey.trim(), 32);
        if (hash.isEmpty()) return "";
        String topic = "md_hostkey_" + hash;
        return queryCloudRendezvousByTopic(topic, "/rendezvous/" + topic + ".json");
    }

    private String queryCloudRendezvousForPin(String pin) {
        if (pin == null || pin.trim().length() != 6) return "";
        String hash = sha256HexPrefix("mirrordroid_pin_" + pin.trim(), 32);
        if (hash.isEmpty()) return "";
        String topic = "md_pin_" + hash;
        return queryCloudRendezvousByTopic(topic, "/pins/" + topic + ".json");
    }

    private boolean hasSavedGoogleAuth() {
        String tok = prefs.getString(KEY_GOOGLE_TOKEN, "");
        String rtok = prefs.getString(KEY_GOOGLE_REFRESH_TOKEN, "");
        return (tok != null && !tok.isEmpty()) || (rtok != null && !rtok.isEmpty());
    }

    private void handleMainFrameLoadFailure(String failingUrl) {
        if (failoverInProgress) {
            return;
        }
        failoverInProgress = true;
        new Thread(() -> {
            try {
                // 1. Check Wi-Fi UDP broadcast for current LAN IP or Global URL
                Map<String, String> found = discoverServersSync(1300);
                String nextTarget = "";
                for (String cand : found.values()) {
                    String b = extractBaseUrl(cand);
                    if (!b.isEmpty() && !b.equals(extractBaseUrl(failingUrl))) {
                        nextTarget = cand;
                        break;
                    }
                }
                // 2. Outside Wi-Fi (4G / Cafe Wi-Fi): resolve via Saved Global, HostKey, or Google Rendezvous
                if (nextTarget.isEmpty()) {
                    nextTarget = resolveRemoteCellularTarget(failingUrl, extractBaseUrl(failingUrl));
                }

                final String resolved = nextTarget;
                runOnUiThread(() -> {
                    if (!resolved.isEmpty()) {
                        Toast.makeText(
                            MainActivity.this,
                            "Mengalihkan otomatis ke jalur Global/Wi-Fi aktif...",
                            Toast.LENGTH_SHORT
                        ).show();
                        openStreamUrl(resolved);
                    } else {
                        Toast.makeText(
                            MainActivity.this,
                            "Tidak dapat terhubung ke " + failingUrl,
                            Toast.LENGTH_LONG
                        ).show();
                        showSetupScreen();
                        renderFoundEndpoints(found);
                    }
                });
            } finally {
                failoverInProgress = false;
            }
        }).start();
    }

    private boolean isServerReachable(String baseUrl, int timeoutMs) {
        try {
            String cleanBase = extractBaseUrl(baseUrl);
            if (cleanBase.isEmpty()) return false;
            String resp = httpGetText(cleanBase + "/v1/status", timeoutMs);
            if (resp != null && resp.contains("\"online\"")) {
                if (resp.contains("\"globalUrl\"")) {
                    try {
                        JSONObject obj = new JSONObject(resp);
                        String gUrl = obj.optString("globalUrl", "").trim().replaceAll("/+$", "");
                        if (!gUrl.isEmpty() && !gUrl.contains("test-publish") && (gUrl.startsWith("https://") || gUrl.startsWith("http://"))) {
                            prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, gUrl).apply();
                        }
                    } catch (Exception ignored) {
                    }
                }
                return true;
            }
        } catch (Exception ignored) {
        }
        return false;
    }

    private void openStreamUrl(String url) {
        String target = normalizeConnectUrl(url);
        if (target.isEmpty()) {
            showSetupScreen();
            return;
        }
        String gParam = extractQueryParam(target, "g");
        if (!gParam.isEmpty() && gParam.startsWith("https://")) {
            String cleanGlobal = extractBaseUrl(gParam);
            if (!cleanGlobal.isEmpty()) {
                prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, cleanGlobal).apply();
            }
        }
        String kParam = extractQueryParam(target, "k");
        if (!kParam.isEmpty() && kParam.startsWith("hostkey_")) {
            prefs.edit().putString(KEY_SAVED_HOST_KEY, kParam).apply();
        }
        String base = extractBaseUrl(target);
        if (!base.isEmpty()) {
            currentServerBaseUrl = base;
            if (base.startsWith("https://")) {
                prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, base).apply();
            }
        }
        if (hasSavedGoogleAuth() && target.contains("?quick=1")) {
            target = base.isEmpty() ? target.replace("?quick=1", "") : (base + "/");
        } else if (!hasSavedGoogleAuth()
                && !target.contains("/c/")
                && !target.contains("quick=1")
                && !target.contains("k=hostkey_")) {
            target = target.endsWith("/") ? (target + "?quick=1") : (target + "/?quick=1");
        }

        // Verify reachability off the UI thread before loading WebView so expired trycloudflare/LAN links auto-failover cleanly.
        String savedGlobal = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
        if (savedGlobal.contains("test-publish")) {
            prefs.edit().remove(KEY_SAVED_GLOBAL_LINK).apply();
            savedGlobal = "";
        }
        final String activeGlobal = savedGlobal;
        if (!base.isEmpty() && !base.equals(lastVerifiedReachableBase)) {
            final String candidateTarget = target;
            final String targetBase = base;
            new Thread(() -> {
                int timeout = isPrivateLanBase(targetBase) ? 1100 : 2800;
                if (isServerReachable(targetBase, timeout)) {
                    lastVerifiedReachableBase = targetBase;
                    runOnUiThread(() -> loadWebViewNow(candidateTarget, targetBase));
                } else if (isPrivateLanBase(targetBase) && !activeGlobal.isEmpty() && isServerReachable(activeGlobal, 2800)) {
                    lastVerifiedReachableBase = activeGlobal;
                    String switched = rewriteTargetToBase(candidateTarget, activeGlobal);
                    runOnUiThread(() -> {
                        Toast.makeText(
                            MainActivity.this,
                            "Beralih otomatis ke Link Global HTTPS (beda jaringan)...",
                            Toast.LENGTH_SHORT
                        ).show();
                        loadWebViewNow(switched, activeGlobal);
                    });
                } else {
                    runOnUiThread(() -> handleMainFrameLoadFailure(candidateTarget));
                }
            }).start();
            return;
        }

        loadWebViewNow(target, base);
    }

    private void loadWebViewNow(String target, String base) {
        if (base != null && !base.isEmpty()) {
            currentServerBaseUrl = base;
        }
        rootContainer.removeAllViews();
        rootContainer.addView(streamContainer, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
        webView.loadUrl(target);
    }

    private Map<String, String> discoverServersSync(int listenWindowMs) {
        Map<String, String> endpoints = new LinkedHashMap<>();
        DatagramSocket sock = null;
        boolean preferGoogle = hasSavedGoogleAuth();
        String suffix = preferGoogle ? "/" : "/?quick=1";
        try {
            sock = new DatagramSocket();
            sock.setBroadcast(true);
            sock.setSoTimeout(Math.max(400, listenWindowMs));
            byte[] msg = "MIRRORDROID_DISCOVER".getBytes(StandardCharsets.UTF_8);
            InetAddress bcast = InetAddress.getByName("255.255.255.255");
            sock.send(new DatagramPacket(msg, msg.length, bcast, DISCOVERY_UDP_PORT));

            long end = System.currentTimeMillis() + listenWindowMs;
            byte[] buf = new byte[2048];
            while (System.currentTimeMillis() < end) {
                DatagramPacket pkt = new DatagramPacket(buf, buf.length);
                try {
                    sock.receive(pkt);
                    String jsonStr = new String(pkt.getData(), 0, pkt.getLength(), StandardCharsets.UTF_8);
                    JSONObject obj = new JSONObject(jsonStr);
                    if ("mirrordroid-signaling".equals(obj.optString("service"))) {
                        int port = obj.optInt("port", 8080);
                        String hostName = obj.optString("hostname", "Laptop");
                        String lanUrl = "http://" + pkt.getAddress().getHostAddress() + ":" + port + suffix;
                        endpoints.put(hostName + " (Wi-Fi)", lanUrl);
                        String gUrl = obj.optString("globalUrl", "");
                        if (gUrl != null && !gUrl.isEmpty()) {
                            String cleanGlobal = gUrl.replaceAll("/+$", "");
                            prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, cleanGlobal).apply();
                            endpoints.put(hostName + " (Global HTTPS)", cleanGlobal + suffix);
                        }
                    }
                } catch (SocketTimeoutException ignored) {
                    break;
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (sock != null) sock.close();
        }

        // Automatic fallback: High-speed parallel subnet scan when UDP broadcast is dropped by router isolation
        if (endpoints.isEmpty()) {
            scanSubnetFallback(endpoints, suffix);
        }
        return endpoints;
    }

    private String getLocalDeviceIp() {
        try {
            for (Enumeration<NetworkInterface> en = NetworkInterface.getNetworkInterfaces(); en.hasMoreElements();) {
                NetworkInterface intf = en.nextElement();
                for (Enumeration<InetAddress> enumIpAddr = intf.getInetAddresses(); enumIpAddr.hasMoreElements();) {
                    InetAddress inetAddress = enumIpAddr.nextElement();
                    if (!inetAddress.isLoopbackAddress() && inetAddress instanceof Inet4Address) {
                        String ip = inetAddress.getHostAddress();
                        if (ip != null && !ip.startsWith("127.") && !ip.startsWith("169.254.")) {
                            return ip;
                        }
                    }
                }
            }
        } catch (Exception ignored) {}
        return "";
    }

    private void scanSubnetFallback(Map<String, String> endpoints, String suffix) {
        String phoneIp = getLocalDeviceIp();
        Set<String> subnets = new LinkedHashSet<>();
        if (!phoneIp.isEmpty() && phoneIp.contains(".")) {
            String pfx = phoneIp.substring(0, phoneIp.lastIndexOf('.') + 1);
            subnets.add(pfx);
        }
        subnets.add("192.168.1.");
        subnets.add("192.168.0.");

        ExecutorService pool = Executors.newFixedThreadPool(40);
        List<Future<?>> futures = new ArrayList<>();
        for (String subnet : subnets) {
            for (int i = 1; i <= 254; i++) {
                final String ip = subnet + i;
                futures.add(pool.submit(() -> {
                    try {
                        URL u = new URL("http://" + ip + ":8080/v1/status");
                        HttpURLConnection conn = (HttpURLConnection) u.openConnection();
                        conn.setConnectTimeout(220);
                        conn.setReadTimeout(300);
                        conn.setRequestMethod("GET");
                        if (conn.getResponseCode() == 200) {
                            ByteArrayOutputStream bos = new ByteArrayOutputStream();
                            try (InputStream is = conn.getInputStream()) {
                                byte[] b = new byte[1024];
                                int n;
                                while ((n = is.read(b)) != -1) {
                                    bos.write(b, 0, n);
                                    if (bos.size() > 4096) break;
                                }
                            }
                            String body = new String(bos.toByteArray(), StandardCharsets.UTF_8);
                            if (body.contains("\"mirrordroid") || body.contains("\"MirrorDroid") || body.contains("\"status\":")) {
                                JSONObject obj = new JSONObject(body);
                                String host = obj.optString("hostname", "Laptop " + ip);
                                String lanUrl = "http://" + ip + ":8080" + suffix;
                                synchronized (endpoints) {
                                    endpoints.put(host + " (" + ip + ")", lanUrl);
                                    String gUrl = obj.optString("globalUrl", "");
                                    if (gUrl != null && !gUrl.isEmpty()) {
                                        endpoints.put(host + " (Global HTTPS)", gUrl.replaceAll("/+$", "") + suffix);
                                    }
                                }
                            }
                        }
                        conn.disconnect();
                    } catch (Exception ignored) {}
                }));
            }
        }

        try {
            for (Future<?> f : futures) {
                try {
                    f.get(1800, TimeUnit.MILLISECONDS);
                } catch (Exception ignored) {}
            }
        } finally {
            pool.shutdownNow();
        }
    }

    private void scanWifiServers() {
        scanWifiServers(false);
    }

    private void scanWifiServers(boolean autoConnectFirst) {
        txtScanStatus.setText("Memindai Wi-Fi lokal (UDP & Subnet)...");
        foundListLayout.removeAllViews();

        new Thread(() -> {
            Map<String, String> endpoints = discoverServersSync(1700);
            runOnUiThread(() -> {
                renderFoundEndpoints(endpoints);
                if (autoConnectFirst && !endpoints.isEmpty() && rootContainer.getChildAt(0) == setupView) {
                    String nextUrl = endpoints.values().iterator().next();
                    inputLink.setText(nextUrl);
                    prefs.edit().putString(KEY_SAVED_LINK, nextUrl).apply();
                    openStreamUrl(nextUrl);
                }
            });
        }).start();
    }

    private void renderFoundEndpoints(Map<String, String> endpoints) {
        foundListLayout.removeAllViews();
        if (endpoints.isEmpty()) {
            txtScanStatus.setText("Belum ada laptop ditemukan di Wi-Fi. Pastikan 'Kehadiran Online' aktif di laptop atau tempel link di atas.");
            return;
        }
        txtScanStatus.setText("Ditemukan komputer aktif — sentuh untuk menyambungkan:");
        for (Map.Entry<String, String> entry : endpoints.entrySet()) {
            if (discoveredFallbackBaseUrl.isEmpty()) {
                discoveredFallbackBaseUrl = extractBaseUrl(entry.getValue());
            }
            Button itemBtn = new Button(this);
            itemBtn.setText(entry.getKey() + "\n" + entry.getValue());
            itemBtn.setAllCaps(false);
            itemBtn.setTextSize(12);
            itemBtn.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            itemBtn.setTextColor(Color.parseColor("#3FB950"));
            itemBtn.setBackground(cardBg("#0D1117", "#238636", 8));
            itemBtn.setPadding(dp(12), dp(10), dp(12), dp(10));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            );
            lp.setMargins(0, dp(6), 0, 0);
            itemBtn.setLayoutParams(lp);
            itemBtn.setOnClickListener(v -> {
                String url = entry.getValue();
                inputLink.setText(url);
                prefs.edit().putString(KEY_SAVED_LINK, url).apply();
                openStreamUrl(url);
            });
            foundListLayout.addView(itemBtn);
        }
    }

    private void setLandscapeMode(boolean landscape) {
        runOnUiThread(() -> {
            if (landscape) {
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
                getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                );
            } else {
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
                getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
            }
        });
    }

    @Override
    public void onBackPressed() {
        if (rootContainer.getChildAt(0) == streamContainer) {
            if (webView.canGoBack()) {
                webView.goBack();
            } else {
                showSetupScreen();
            }
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (globalUrlReceiverRegistered) {
            try {
                unregisterReceiver(globalUrlReceiver);
            } catch (Exception ignored) {
            }
            globalUrlReceiverRegistered = false;
        }
        if (webView != null) {
            try {
                webView.stopLoading();
                webView.removeAllViews();
                webView.destroy();
            } catch (Exception ignored) {
            }
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshCastCardState();
    }

    private void addPhoneToLaptopCastCard(LinearLayout inner) {
        TextView lblCastSec = new TextView(this);
        lblCastSec.setText("📱 Kirim Layar HP ke Laptop (Tanpa Developer Mode)");
        lblCastSec.setTextSize(13.5f);
        lblCastSec.setTypeface(null, Typeface.BOLD);
        lblCastSec.setTextColor(Color.parseColor("#38BDF8"));
        lblCastSec.setPadding(dp(4), dp(2), 0, dp(6));
        inner.addView(lblCastSec);

        LinearLayout castCard = new LinearLayout(this);
        castCard.setOrientation(LinearLayout.VERTICAL);
        castCard.setBackground(cardBg("#0E1A2E", "#0EA5E9", 18));
        castCard.setPadding(dp(14), dp(14), dp(14), dp(14));
        LinearLayout.LayoutParams cLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        cLp.setMargins(0, 0, 0, dp(16));
        castCard.setLayoutParams(cLp);

        TextView desc = new TextView(this);
        desc.setText("Mirror & kendalikan HP ini dari MirrorDroid Desktop tanpa kabel USB dan tanpa mengaktifkan Opsi Developer.");
        desc.setTextSize(11.5f);
        desc.setTextColor(Color.parseColor("#CBD5E1"));
        desc.setPadding(0, 0, 0, dp(8));
        castCard.addView(desc);

        txtAccStatus = new TextView(this);
        txtAccStatus.setTextSize(11.5f);
        txtAccStatus.setPadding(0, 0, 0, dp(8));
        castCard.addView(txtAccStatus);

        Button btnAcc = new Button(this);
        btnAcc.setText("⚙ Aktifkan Sentuh, Keyboard & Clipboard (Aksesibilitas)");
        btnAcc.setAllCaps(false);
        btnAcc.setTextSize(12f);
        btnAcc.setTextColor(Color.parseColor("#E2E8F0"));
        btnAcc.setBackground(cardBg("#1E293B", "#475569", 12));
        btnAcc.setPadding(dp(12), dp(8), dp(12), dp(8));
        LinearLayout.LayoutParams accLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        accLp.setMargins(0, 0, 0, dp(10));
        btnAcc.setLayoutParams(accLp);
        btnAcc.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
                Toast.makeText(this, "Pilih 'MirrorDroid Kontrol Layar' lalu aktifkan.", Toast.LENGTH_LONG).show();
            } catch (Exception e) {
                Toast.makeText(this, "Buka Setelan > Aksesibilitas > MirrorDroid Kontrol Layar", Toast.LENGTH_LONG).show();
            }
        });
        castCard.addView(btnAcc);

        inputCastIp = new EditText(this);
        inputCastIp.setHint("IP Wi-Fi Laptop (kosongkan untuk deteksi otomatis)");
        inputCastIp.setText(prefs.getString(KEY_LAST_DESKTOP_IP, ""));
        inputCastIp.setSingleLine(true);
        inputCastIp.setTextColor(Color.WHITE);
        inputCastIp.setHintTextColor(Color.parseColor("#64748B"));
        inputCastIp.setTextSize(13f);
        inputCastIp.setBackground(cardBg("#090F1C", "#334155", 10));
        inputCastIp.setPadding(dp(12), dp(10), dp(12), dp(10));
        LinearLayout.LayoutParams ipLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        ipLp.setMargins(0, 0, 0, dp(10));
        inputCastIp.setLayoutParams(ipLp);
        castCard.addView(inputCastIp);

        btnStartCast = new Button(this);
        btnStartCast.setAllCaps(false);
        btnStartCast.setTextSize(14f);
        btnStartCast.setTypeface(null, Typeface.BOLD);
        btnStartCast.setTextColor(Color.WHITE);
        btnStartCast.setPadding(dp(14), dp(12), dp(14), dp(12));
        btnStartCast.setOnClickListener(v -> {
            if (ScreenShareService.isRunning()) {
                Intent stopIt = new Intent(this, ScreenShareService.class);
                stopIt.setAction(ScreenShareService.ACTION_STOP);
                startService(stopIt);
                if (txtCastStatus != null) txtCastStatus.setText("Status: Mirroring dihentikan.");
                btnStartCast.postDelayed(this::refreshCastCardState, 300);
            } else {
                startPhoneCastFlow();
            }
        });
        castCard.addView(btnStartCast);

        txtCastStatus = new TextView(this);
        txtCastStatus.setText("Di Laptop: klik '📱 Terima dari Aplikasi HP' di menu Connect a Device.");
        txtCastStatus.setTextSize(11f);
        txtCastStatus.setTextColor(Color.parseColor("#94A3B8"));
        txtCastStatus.setPadding(0, dp(8), 0, 0);
        castCard.addView(txtCastStatus);

        inner.addView(castCard);
        refreshCastCardState();
    }

    private void refreshCastCardState() {
        if (txtAccStatus != null) {
            boolean accOn = MirrorAccessibilityService.isServiceEnabled();
            txtAccStatus.setText(accOn
                ? "● Kontrol Sentuh, Keyboard & Clipboard: AKTIF"
                : "○ Kontrol Sentuh, Keyboard & Clipboard: Belum Aktif (aktifkan di Aksesibilitas)");
            txtAccStatus.setTextColor(Color.parseColor(accOn ? "#34D399" : "#FBBF24"));
        }
        if (btnStartCast != null) {
            boolean casting = ScreenShareService.isRunning();
            btnStartCast.setText(casting ? "⏹ Hentikan Mirror ke Laptop" : "▶ Mulai Mirror Layar HP ke Laptop");
            btnStartCast.setBackground(cardBg(casting ? "#DC2626" : "#0284C7", casting ? "#F87171" : "#38BDF8", 12));
        }
        if (txtCastStatus != null) {
            String err = ScreenShareService.getLastError();
            String st = ScreenShareService.getLastStatus();
            if (err != null && !err.isEmpty() && !ScreenShareService.isRunning()) {
                txtCastStatus.setText("⚠ " + err);
                txtCastStatus.setTextColor(Color.parseColor("#FCA5A5"));
            } else if (st != null && !st.isEmpty()) {
                txtCastStatus.setText(st);
                txtCastStatus.setTextColor(Color.parseColor(ScreenShareService.isRunning() ? "#34D399" : "#94A3B8"));
            }
        }
    }

    private void startPhoneCastFlow() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, REQ_NOTIF_PERM);
            }
        }
        String typed = inputCastIp != null ? inputCastIp.getText().toString().trim() : "";
        if (!typed.isEmpty()) {
            launchScreenCapturePrompt(typed);
            return;
        }
        if (txtCastStatus != null) txtCastStatus.setText("Mencari Laptop MirrorDroid di Wi-Fi...");
        if (btnStartCast != null) btnStartCast.setEnabled(false);
        new Thread(() -> {
            String foundIp = "";
            try {
                Map<String, String> found = discoverServersSync(1500);
                for (String cand : found.values()) {
                    try {
                        String host = new URL(extractBaseUrl(cand)).getHost();
                        if (host != null && !host.isEmpty() && Character.isDigit(host.charAt(0))) {
                            foundIp = host;
                            break;
                        }
                    } catch (Exception ignored) {
                    }
                }
            } catch (Exception ignored) {
            }
            if (foundIp.isEmpty()) {
                foundIp = prefs.getString(KEY_LAST_DESKTOP_IP, "");
            }
            final String resolved = foundIp;
            runOnUiThread(() -> {
                if (btnStartCast != null) btnStartCast.setEnabled(true);
                if (resolved.isEmpty()) {
                    if (txtCastStatus != null) {
                        txtCastStatus.setText("Laptop tidak ditemukan otomatis. Masukkan IP Wi-Fi Laptop.");
                    }
                    Toast.makeText(this, "Masukkan IP Wi-Fi Laptop (contoh: 192.168.1.5)", Toast.LENGTH_LONG).show();
                } else {
                    if (inputCastIp != null) inputCastIp.setText(resolved);
                    launchScreenCapturePrompt(resolved);
                }
            });
        }).start();
    }

    private void launchScreenCapturePrompt(String desktopIp) {
        pendingCastIp = desktopIp.trim();
        prefs.edit().putString(KEY_LAST_DESKTOP_IP, pendingCastIp).apply();
        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        if (mpm == null) {
            Toast.makeText(this, "MediaProjection tidak didukung di perangkat ini.", Toast.LENGTH_SHORT).show();
            return;
        }
        startActivityForResult(mpm.createScreenCaptureIntent(), REQ_MEDIA_PROJECTION);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_MEDIA_PROJECTION) {
            if (resultCode == RESULT_OK && data != null && !pendingCastIp.isEmpty()) {
                Intent svc = new Intent(this, ScreenShareService.class);
                svc.setAction(ScreenShareService.ACTION_START);
                svc.putExtra(ScreenShareService.EXTRA_RESULT_CODE, resultCode);
                svc.putExtra(ScreenShareService.EXTRA_RESULT_DATA, data);
                svc.putExtra(ScreenShareService.EXTRA_DESKTOP_IP, pendingCastIp);
                svc.putExtra(ScreenShareService.EXTRA_VIDEO_PORT, 27190);
                svc.putExtra(ScreenShareService.EXTRA_CONTROL_PORT, 27191);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startForegroundService(svc);
                } else {
                    startService(svc);
                }
                if (txtCastStatus != null) {
                    txtCastStatus.setText("Menghubungkan ke Laptop " + pendingCastIp + "...");
                    txtCastStatus.setTextColor(Color.parseColor("#38BDF8"));
                }
                if (btnStartCast != null) {
                    btnStartCast.postDelayed(this::refreshCastCardState, 500);
                    btnStartCast.postDelayed(this::refreshCastCardState, 1500);
                    btnStartCast.postDelayed(this::refreshCastCardState, 3000);
                }
            } else {
                if (txtCastStatus != null) txtCastStatus.setText("Izin rekam layar dibatalkan.");
            }
        }
    }

    private String httpGetText(String targetUrl, int timeoutMs) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(targetUrl).openConnection();
        conn.setConnectTimeout(timeoutMs);
        conn.setReadTimeout(timeoutMs);
        conn.setRequestMethod("GET");
        conn.setRequestProperty("User-Agent", "MirrorDroidAndroid/1.0");
        try {
            InputStream is = conn.getResponseCode() < 400 ? conn.getInputStream() : conn.getErrorStream();
            if (is == null) return "";
            BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) {
                if (sb.length() > 0) sb.append('\n');
                sb.append(line);
            }
            return sb.toString();
        } finally {
            conn.disconnect();
        }
    }

    private JSONObject httpPostJson(String targetUrl, JSONObject payload, int timeoutMs) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(targetUrl).openConnection();
        conn.setConnectTimeout(timeoutMs);
        conn.setReadTimeout(timeoutMs);
        conn.setRequestMethod("POST");
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        conn.setRequestProperty("User-Agent", "MirrorDroidAndroid/1.0");
        byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
        try {
            try (OutputStream os = conn.getOutputStream()) {
                os.write(body);
            }
            int statusCode = conn.getResponseCode();
            InputStream is = statusCode < 400 ? conn.getInputStream() : conn.getErrorStream();
            if (is == null) {
                JSONObject errObj = new JSONObject();
                errObj.put("status", "error");
                errObj.put("error", "HTTP " + statusCode);
                return errObj;
            }
            BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) sb.append(line);
            String rawText = sb.toString().trim();
            if (rawText.startsWith("{")) {
                return new JSONObject(rawText);
            }
            JSONObject fallback = new JSONObject();
            fallback.put("status", "error");
            fallback.put("error", "HTTP " + statusCode + (rawText.isEmpty() ? "" : ": " + rawText.substring(0, Math.min(120, rawText.length()))));
            return fallback;
        } finally {
            conn.disconnect();
        }
    }

    private Map<String, String> parseQueryParams(String requestTarget) {
        Map<String, String> out = new LinkedHashMap<>();
        int qIdx = requestTarget.indexOf('?');
        if (qIdx < 0 || qIdx >= requestTarget.length() - 1) return out;
        String query = requestTarget.substring(qIdx + 1);
        for (String pair : query.split("&")) {
            int eq = pair.indexOf('=');
            try {
                if (eq > 0) {
                    String k = URLDecoder.decode(pair.substring(0, eq), "UTF-8");
                    String v = URLDecoder.decode(pair.substring(eq + 1), "UTF-8");
                    out.put(k, v);
                }
            } catch (Exception ignored) {
            }
        }
        return out;
    }

    private void writeHttpHtml(Socket client, int statusCode, String statusText, String html) {
        try {
            byte[] content = html.getBytes(StandardCharsets.UTF_8);
            String headers =
                "HTTP/1.1 " + statusCode + " " + statusText + "\r\n"
                + "Content-Type: text/html; charset=utf-8\r\n"
                + "Content-Length: " + content.length + "\r\n"
                + "Connection: close\r\n\r\n";
            OutputStream os = client.getOutputStream();
            os.write(headers.getBytes(StandardCharsets.US_ASCII));
            os.write(content);
            os.flush();
        } catch (Exception ignored) {
        }
    }

    private void startGoogleLoginFlow() {
        if (oauthFlowRunning) {
            return;
        }
        oauthFlowRunning = true;
        runOnUiThread(() -> Toast.makeText(
            MainActivity.this,
            "Menghubungkan ke server MirrorDroid untuk Login Google...",
            Toast.LENGTH_SHORT
        ).show());

        new Thread(() -> {
            ServerSocket serverSocket = null;
            try {
                // Background discovery probe (non-blocking for 4G cellular login)
                String resolvedBaseUrl = "";
                try {
                    resolvedBaseUrl = resolveReachableServerBase(currentServerBaseUrl);
                } catch (Exception ignored) {
                }
                if (!resolvedBaseUrl.isEmpty()) {
                    lastVerifiedReachableBase = resolvedBaseUrl;
                    currentServerBaseUrl = resolvedBaseUrl;
                    if (resolvedBaseUrl.startsWith("https://")) {
                        prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, resolvedBaseUrl).apply();
                    }
                }
                final String targetServerBase = resolvedBaseUrl;

                String clientId = DEFAULT_DESKTOP_CLIENT_ID;
                if (!targetServerBase.isEmpty()) {
                    try {
                        JSONObject statusJson = new JSONObject(httpGetText(targetServerBase + "/v1/status", 2500));
                        String desktopId = statusJson.optString("googleDesktopClientId", "").trim();
                        if (!desktopId.isEmpty()) {
                            clientId = desktopId;
                        }
                    } catch (Exception ignored) {
                    }
                }

                byte[] verifierBytes = new byte[32];
                new SecureRandom().nextBytes(verifierBytes);
                String codeVerifier = Base64.encodeToString(
                    verifierBytes, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING
                );
                byte[] challengeDigest = MessageDigest.getInstance("SHA-256").digest(
                    codeVerifier.getBytes(StandardCharsets.US_ASCII)
                );
                String codeChallenge = Base64.encodeToString(
                    challengeDigest, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING
                );
                String expectedState = UUID.randomUUID().toString().replace("-", "");

                serverSocket = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"));
                serverSocket.setSoTimeout(180000);
                int port = serverSocket.getLocalPort();
                String redirectUri = "http://127.0.0.1:" + port;

                String authUrl = "https://accounts.google.com/o/oauth2/v2/auth"
                    + "?client_id=" + URLEncoder.encode(clientId, "UTF-8")
                    + "&redirect_uri=" + URLEncoder.encode(redirectUri, "UTF-8")
                    + "&response_type=code"
                    + "&scope=" + URLEncoder.encode("openid email profile", "UTF-8")
                    + "&code_challenge=" + URLEncoder.encode(codeChallenge, "UTF-8")
                    + "&code_challenge_method=S256"
                    + "&state=" + URLEncoder.encode(expectedState, "UTF-8")
                    + "&access_type=offline"
                    + "&prompt=" + URLEncoder.encode("consent select_account", "UTF-8");

                runOnUiThread(() -> {
                    try {
                        Intent browserIntent = new Intent(Intent.ACTION_VIEW, Uri.parse(authUrl));
                        Bundle customTabExtras = new Bundle();
                        customTabExtras.putBinder("android.support.customtabs.extra.SESSION", null);
                        browserIntent.putExtras(customTabExtras);
                        browserIntent.putExtra("android.support.customtabs.extra.TOOLBAR_COLOR", Color.parseColor("#0D1117"));
                        startActivity(browserIntent);
                    } catch (Exception fallbackErr) {
                        try {
                            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(authUrl)));
                        } catch (Exception e2) {
                            Toast.makeText(
                                MainActivity.this,
                                "Gagal membuka browser Chrome untuk login Google.",
                                Toast.LENGTH_LONG
                            ).show();
                        }
                    }
                });

                long deadline = System.currentTimeMillis() + 180000;
                while (System.currentTimeMillis() < deadline) {
                    Socket client = serverSocket.accept();
                    try {
                        client.setSoTimeout(5000);
                        BufferedReader reader = new BufferedReader(
                            new InputStreamReader(client.getInputStream(), StandardCharsets.US_ASCII)
                        );
                        String requestLine = reader.readLine();
                        if (requestLine == null || requestLine.trim().isEmpty()) {
                            continue;
                        }
                        String headerLine;
                        while ((headerLine = reader.readLine()) != null && !headerLine.isEmpty()) {
                            // drain HTTP headers
                        }

                        String[] parts = requestLine.split(" ");
                        String requestTarget = parts.length >= 2 ? parts[1] : "/";
                        if (requestTarget.startsWith("/favicon.ico")) {
                            OutputStream os = client.getOutputStream();
                            os.write("HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                            os.flush();
                            continue;
                        }

                        Map<String, String> params = parseQueryParams(requestTarget);
                        String code = params.get("code");
                        String errParam = params.get("error");
                        String returnedState = params.get("state");

                        if (errParam != null && !errParam.isEmpty()) {
                            writeHttpHtml(
                                client, 200, "OK",
                                "<html><body style='font-family:sans-serif;background:#0d1117;color:#f85149;text-align:center;padding:40px;'>"
                                + "<h2>Login Google Dibatalkan</h2><p>" + errParam + "</p></body></html>"
                            );
                            final String msg = errParam;
                            runOnUiThread(() -> Toast.makeText(MainActivity.this, "Login Google dibatalkan: " + msg, Toast.LENGTH_LONG).show());
                            break;
                        }

                        if (code != null && !code.isEmpty()) {
                            if (returnedState != null && !expectedState.equals(returnedState)) {
                                writeHttpHtml(
                                    client, 400, "Bad Request",
                                    "<html><body style='font-family:sans-serif;text-align:center;padding:40px;'><h2>State OAuth tidak cocok.</h2></body></html>"
                                );
                                break;
                            }

                            JSONObject reqBody = new JSONObject();
                            reqBody.put("code", code);
                            reqBody.put("codeVerifier", codeVerifier);
                            reqBody.put("redirectUri", redirectUri);
                            reqBody.put("clientId", clientId);

                            JSONObject exResp = null;
                            String usedServerBase = targetServerBase;
                            List<String> exchangeTargets = collectCandidateBaseUrls(targetServerBase);
                            Exception lastEx = null;
                            if (!targetServerBase.isEmpty()) {
                                for (String candBase : exchangeTargets) {
                                    try {
                                        exResp = httpPostJson(candBase + "/v1/auth/google-exchange", reqBody, 6000);
                                        usedServerBase = candBase;
                                        break;
                                    } catch (Exception netErr) {
                                        lastEx = netErr;
                                    }
                                }
                            }

                            // Direct Google OAuth token exchange fallback (for 4G cellular data outside Wi-Fi)
                            if (exResp == null) {
                                try {
                                    String tokenEndpoint = "https://oauth2.googleapis.com/token";
                                    String formBody = "code=" + URLEncoder.encode(code, "UTF-8")
                                        + "&client_id=" + URLEncoder.encode(clientId, "UTF-8")
                                        + "&client_secret=" + URLEncoder.encode(GOOGLE_CLIENT_SECRET, "UTF-8")
                                        + "&redirect_uri=" + URLEncoder.encode(redirectUri, "UTF-8")
                                        + "&grant_type=authorization_code"
                                        + "&code_verifier=" + URLEncoder.encode(codeVerifier, "UTF-8");
                                    byte[] postBytes = formBody.getBytes(StandardCharsets.UTF_8);

                                    HttpURLConnection gConn = (HttpURLConnection) new URL(tokenEndpoint).openConnection();
                                    gConn.setRequestMethod("POST");
                                    gConn.setDoOutput(true);
                                    gConn.setConnectTimeout(10000);
                                    gConn.setReadTimeout(10000);
                                    gConn.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                                    gConn.setRequestProperty("User-Agent", "MirrorDroidMobile/1.0");
                                    try (OutputStream os = gConn.getOutputStream()) {
                                        os.write(postBytes);
                                    }

                                    int gStatus = gConn.getResponseCode();
                                    InputStream is = gStatus < 400 ? gConn.getInputStream() : gConn.getErrorStream();
                                    BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8));
                                    StringBuilder sb = new StringBuilder();
                                    String line;
                                    while ((line = br.readLine()) != null) sb.append(line);
                                    gConn.disconnect();

                                    JSONObject gJson = new JSONObject(sb.toString());
                                    String gIdTok = gJson.optString("id_token", "");
                                    if (!gIdTok.isEmpty()) {
                                        exResp = new JSONObject();
                                        exResp.put("status", "authenticated");
                                        exResp.put("idToken", gIdTok);
                                        exResp.put("refreshToken", gJson.optString("refresh_token", ""));
                                        String[] jwtParts = gIdTok.split("\\.");
                                        if (jwtParts.length >= 2) {
                                            byte[] decodedPayload = Base64.decode(jwtParts[1], Base64.URL_SAFE | Base64.NO_PADDING);
                                            JSONObject pObj = new JSONObject(new String(decodedPayload, StandardCharsets.UTF_8));
                                            JSONObject uObj = new JSONObject();
                                            uObj.put("sub", pObj.optString("sub", ""));
                                            uObj.put("name", pObj.optString("name", "Abzaa"));
                                            uObj.put("email", pObj.optString("email", ""));
                                            exResp.put("user", uObj);
                                        }
                                    }
                                } catch (Exception directEx) {
                                    lastEx = directEx;
                                }
                            }
                            if (exResp == null) {
                                throw lastEx != null ? lastEx : new Exception("Gagal menghubungi server untuk verifikasi Google.");
                            }

                            String idToken = exResp.optString("idToken", "");
                            String refreshToken = exResp.optString("refreshToken", "");
                            JSONObject uObj = exResp.optJSONObject("user");
                            String userEmail = uObj != null ? uObj.optString("email", "") : "";
                            String userName = uObj != null ? uObj.optString("name", "Abzaa") : "Abzaa";
                            String resolvedBase = usedServerBase;
                            String liveGlobal = "";
                            if (!userEmail.isEmpty()) {
                                for (int att = 0; att < 3; att++) {
                                    liveGlobal = queryCloudRendezvousForGoogleUser(userEmail);
                                    if (!liveGlobal.isEmpty()) break;
                                    try { Thread.sleep(500); } catch (Exception ignored) {}
                                }
                            }
                            if (liveGlobal.isEmpty()) {
                                String curG = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
                                if (!curG.contains("test-publish") && isServerReachable(curG, 2000)) {
                                    liveGlobal = curG;
                                }
                            }
                            if (!liveGlobal.isEmpty()) {
                                prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, liveGlobal).apply();
                            }
                            // Keep usedServerBase if it is reachable (prefer Wi-Fi ultra low latency)
                            if (resolvedBase.isEmpty() || !isServerReachable(resolvedBase, 1000)) {
                                if (!liveGlobal.isEmpty()) {
                                    resolvedBase = liveGlobal;
                                }
                            }
                            final String finalServerBase = resolvedBase;
                            if ("authenticated".equals(exResp.optString("status")) && !idToken.isEmpty()) {
                                SharedPreferences.Editor ed = prefs.edit().putString(KEY_GOOGLE_TOKEN, idToken);
                                if (!refreshToken.isEmpty()) {
                                    ed.putString(KEY_GOOGLE_REFRESH_TOKEN, refreshToken);
                                }
                                if (!userEmail.isEmpty()) {
                                    ed.putString(KEY_GOOGLE_EMAIL, userEmail);
                                }
                                if (!userName.isEmpty()) {
                                    ed.putString(KEY_GOOGLE_NAME, userName);
                                }
                                if (finalServerBase.startsWith("https://")) {
                                    ed.putString(KEY_SAVED_GLOBAL_LINK, finalServerBase);
                                }
                                if (prefs.getString(KEY_SAVED_LINK, "").isEmpty() && !finalServerBase.isEmpty()) {
                                    ed.putString(KEY_SAVED_LINK, finalServerBase + "/");
                                }
                                ed.apply();
                                writeHttpHtml(
                                    client, 200, "OK",
                                    "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                                    + "<body style='font-family:sans-serif;background:#0d1117;color:#f0f6fc;text-align:center;padding:48px 20px;'>"
                                    + "<h2 style='color:#3fb950;'>Login Google Berhasil!</h2>"
                                    + "<p style='color:#8b949e;'>Mengembalikan ke MirrorDroid Mobile...</p>"
                                    + "<a href='mirrordroid://auth-complete' "
                                    + "style='display:inline-block;margin-top:16px;padding:12px 20px;background:#238636;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;'>"
                                    + "Kembali ke MirrorDroid</a>"
                                    + "<script>setTimeout(function(){ window.location.href='mirrordroid://auth-complete'; }, 180);</script>"
                                    + "</body></html>"
                                );
                                final String verifiedToken = idToken;
                                runOnUiThread(() -> {
                                    lastVerifiedReachableBase = finalServerBase;
                                    currentServerBaseUrl = finalServerBase;
                                    updateGoogleSetupLabel();
                                    if (!finalServerBase.isEmpty()) {
                                        openStreamUrl(finalServerBase + "/");
                                    } else {
                                        showSetupScreen();
                                        Toast.makeText(
                                            MainActivity.this,
                                            "Login Google berhasil (" + userEmail + "). Nyalakan Kehadiran Online di laptop untuk menyambung.",
                                            Toast.LENGTH_LONG
                                        ).show();
                                    }
                                });
                            } else {
                                String errMsg = exResp.optString("error", "Gagal menukar token Google.");
                                writeHttpHtml(
                                    client, 200, "OK",
                                    "<html><body style='font-family:sans-serif;background:#0d1117;color:#f85149;text-align:center;padding:40px;'>"
                                    + "<h2>Gagal Login Google</h2><p>" + errMsg + "</p></body></html>"
                                );
                                runOnUiThread(() -> Toast.makeText(MainActivity.this, "Google Error: " + errMsg, Toast.LENGTH_LONG).show());
                            }
                            break;
                        }

                        writeHttpHtml(client, 200, "OK", "<html><body>Menunggu OAuth Google...</body></html>");
                    } finally {
                        try {
                            client.close();
                        } catch (Exception ignored) {
                        }
                    }
                }
            } catch (Exception ex) {
                final String msg = ex.getMessage() != null ? ex.getMessage() : "OAuth error";
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "Gagal login Google: " + msg, Toast.LENGTH_LONG).show());
            } finally {
                oauthFlowRunning = false;
                if (serverSocket != null) {
                    try {
                        serverSocket.close();
                    } catch (Exception ignored) {
                    }
                }
            }
        }).start();
    }

    public class MobileBridge {
        @JavascriptInterface
        public String getMobileDeviceId() {
            return mobileDeviceId;
        }

        @JavascriptInterface
        public String getMobileDeviceName() {
            return mobileDeviceName;
        }

        @JavascriptInterface
        public void setLandscape(boolean landscape) {
            setLandscapeMode(landscape);
        }

        @JavascriptInterface
        public void openSetup() {
            runOnUiThread(() -> showSetupScreen());
        }

        @JavascriptInterface
        public void startGoogleLogin() {
            startGoogleLoginFlow();
        }

        @JavascriptInterface
        public void showSoftKeyboard() {
            runOnUiThread(() -> {
                if (webView != null) {
                    webView.requestFocus();
                    InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                    if (imm != null) {
                        imm.showSoftInput(webView, InputMethodManager.SHOW_IMPLICIT);
                    }
                }
            });
        }

        @JavascriptInterface
        public void saveGlobalUrl(String url) {
            if (url != null) {
                String clean = extractBaseUrl(url);
                if (clean.startsWith("https://")) {
                    prefs.edit().putString(KEY_SAVED_GLOBAL_LINK, clean).apply();
                }
            }
        }

        @JavascriptInterface
        public void saveHostKey(String hostKey, String deviceId) {
            if (hostKey != null && hostKey.trim().startsWith("hostkey_")) {
                String hk = hostKey.trim();
                SharedPreferences.Editor ed = prefs.edit().putString(KEY_SAVED_HOST_KEY, hk);
                String g = extractBaseUrl(prefs.getString(KEY_SAVED_GLOBAL_LINK, ""));
                String base = !g.isEmpty() ? g : extractBaseUrl(currentServerBaseUrl);
                if (!base.isEmpty()) {
                    String dev = (deviceId != null && !deviceId.trim().isEmpty()) ? deviceId.trim() : "LAPTOP";
                    ed.putString(KEY_SAVED_LINK, base + "/c/" + dev + "#k=" + hk);
                }
                ed.apply();
            }
        }

        @JavascriptInterface
        public String getSavedGoogleToken() {
            return prefs.getString(KEY_GOOGLE_TOKEN, "");
        }

        @JavascriptInterface
        public String refreshSavedGoogleToken() {
            String refreshTok = prefs.getString(KEY_GOOGLE_REFRESH_TOKEN, "");
            if (refreshTok == null || refreshTok.isEmpty()) {
                return "";
            }
            List<String> candidates = collectCandidateBaseUrls(currentServerBaseUrl);
            for (String baseUrl : candidates) {
                int timeout = isPrivateLanBase(baseUrl) ? 2000 : 8000;
                try {
                    JSONObject reqBody = new JSONObject();
                    reqBody.put("refreshToken", refreshTok);
                    reqBody.put("clientId", DEFAULT_DESKTOP_CLIENT_ID);
                    JSONObject resp = httpPostJson(baseUrl + "/v1/auth/google-refresh", reqBody, timeout);
                    String freshId = resp.optString("idToken", "");
                    if ("authenticated".equals(resp.optString("status")) && !freshId.isEmpty()) {
                        prefs.edit().putString(KEY_GOOGLE_TOKEN, freshId).apply();
                        lastVerifiedReachableBase = baseUrl;
                        return freshId;
                    }
                } catch (Exception ignored) {
                }
            }
            return "";
        }

        @JavascriptInterface
        public void clearGoogleToken() {
            prefs.edit()
                .remove(KEY_GOOGLE_TOKEN)
                .remove(KEY_GOOGLE_REFRESH_TOKEN)
                .remove(KEY_GOOGLE_EMAIL)
                .apply();
        }

        @JavascriptInterface
        public String queryPinRendezvous(String pin) {
            return queryCloudRendezvousForPin(pin);
        }

        @JavascriptInterface
        public String queryGoogleRendezvous() {
            String email = prefs.getString(KEY_GOOGLE_EMAIL, "");
            return queryCloudRendezvousForGoogleUser(email);
        }

        @JavascriptInterface
        public void setFirebaseUrl(String url) {
            if (url != null) {
                prefs.edit().putString("key_firebase_url", url.trim().replaceAll("/+$", "")).apply();
            }
        }

        @JavascriptInterface
        public String getFirebaseUrl() {
            return prefs.getString("key_firebase_url", "");
        }
    }
}
