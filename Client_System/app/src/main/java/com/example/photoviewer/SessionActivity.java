package com.example.photoviewer;

import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.AsyncTask;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.view.Gravity;
import android.util.TypedValue;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.Calendar;
import java.util.Locale;

/**
 * F1 오늘 순공 화면.
 * GET /api_root/sessions/summary/?date=  하루 합계 (순공, 착석, 종류별 차감)
 * GET /api_root/sessions/?date=          그날의 세션 목록
 * GET /api_root/sessions/<id>/           세션 하나의 구간 (누르면)
 * F2: 구간을 누르면 근거 캡처(evidence_image)를 보여 준다. 판정 설정 버튼은 캘리브레이션 화면으로 간다.
 * 세션은 카드로 보여 주고, 시간 막대(TimelineBar)에 차감 구간을 종류별 색으로 그린다.
 * 오늘을 보는 중이고 진행 중인 세션이 있으면 30초마다 새로 받는다.
 */
public class SessionActivity extends AppCompatActivity {


    private String siteUrl;
    private String token;
    private final Calendar day = Calendar.getInstance();

    private TextView textDay;
    private TextView textNet;
    private TextView textBreakdown;
    private TextView textStatus;
    private LinearLayout listSessions;
    private View cardSetup;
    private TextView textSetup;

    private LoadDay taskDay;
    private View btnNextDay;
    private boolean resumed;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable autoRefresh = this::load;
    private static final long REFRESH_MS = 30_000;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_session);

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.sessionRoot), (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });

        textDay = findViewById(R.id.textDay);
        textNet = findViewById(R.id.textNet);
        textBreakdown = findViewById(R.id.textBreakdown);
        textStatus = findViewById(R.id.textSessionStatus);
        listSessions = findViewById(R.id.listSessions);
        cardSetup = findViewById(R.id.cardSetup);
        textSetup = findViewById(R.id.textSetup);
        findViewById(R.id.btnSettings).setOnClickListener(v -> openSettings());
        findViewById(R.id.btnSetup).setOnClickListener(v -> openSettings());

        // 첫 화면이므로 뒤로 가기 대신 게시물 목록(기본 요구조건 3.2, 서버 설정 포함)으로 간다
        findViewById(R.id.btnBack).setOnClickListener(
                v -> startActivity(new Intent(this, MainActivity.class)));
        findViewById(R.id.btnPrevDay).setOnClickListener(v -> moveDay(-1));
        btnNextDay = findViewById(R.id.btnNextDay);
        btnNextDay.setOnClickListener(v -> moveDay(1));
        textDay.setOnClickListener(v -> {   // 날짜를 누르면 오늘로
            day.setTimeInMillis(System.currentTimeMillis());
            load();
        });
        findViewById(R.id.btnRefresh).setOnClickListener(v -> load());
        findViewById(R.id.btnCalibration).setOnClickListener(
                v -> startActivity(new Intent(this, CalibrationActivity.class)));
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        // 게시물 화면의 설정에서 서버나 토큰을 바꾸고 돌아올 수 있어 매번 다시 읽는다
        siteUrl = SettingsDialog.siteUrl(this);
        token = SettingsDialog.token(this);
        load();   // 화면으로 돌아올 때마다 진행 중 세션 시간을 새로 받는다
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        handler.removeCallbacks(autoRefresh);
    }

    private boolean isToday() {
        Calendar now = Calendar.getInstance();
        return day.get(Calendar.YEAR) == now.get(Calendar.YEAR)
                && day.get(Calendar.DAY_OF_YEAR) == now.get(Calendar.DAY_OF_YEAR);
    }

    private void moveDay(int delta) {
        if (delta > 0 && isToday()) {
            return;   // 미래 날짜에는 기록이 없다
        }
        day.add(Calendar.DAY_OF_MONTH, delta);
        load();
    }

    private String dayText() {
        return String.format(Locale.ROOT, "%04d-%02d-%02d", day.get(Calendar.YEAR),
                day.get(Calendar.MONTH) + 1, day.get(Calendar.DAY_OF_MONTH));
    }

    private void load() {
        handler.removeCallbacks(autoRefresh);
        boolean today = isToday();
        textDay.setText(today ? dayText() + " (오늘)" : dayText());
        btnNextDay.setEnabled(!today);
        if (token.isEmpty()) {
            showSetup("서버에 연결하면 노트북 카메라로 잰 순공 시간이 여기에 보입니다.");
            return;
        }
        if (taskDay != null) {
            taskDay.cancel(true);
        }
        taskDay = new LoadDay();
        taskDay.execute(dayText());
    }

    private void openSettings() {
        SettingsDialog.show(this, () -> {
            siteUrl = SettingsDialog.siteUrl(this);
            token = SettingsDialog.token(this);
            load();
        });
    }

    // 연결 전이거나 로그인이 풀렸을 때: 숫자 대신 연결 안내를 보여 준다
    private void showSetup(String message) {
        cardSetup.setVisibility(View.VISIBLE);
        textSetup.setText(message);
        textNet.setText("-:--:--");
        textBreakdown.setText("");
        textStatus.setText("");
        listSessions.removeAllViews();
    }

    // 초 -> "1:05:09"
    static String hms(long sec) {
        return String.format(Locale.ROOT, "%d:%02d:%02d", sec / 3600, sec / 60 % 60, sec % 60);
    }

    // ISO 시각 "2026-12-06T10:03:12.5+09:00" -> "10:03:12" (서버가 한국 시간으로 준다)
    static String clock(String iso) {
        return iso != null && iso.length() >= 19 ? iso.substring(11, 19) : "";
    }

    static String kindName(String kind) {
        switch (kind) {
            case "phone":
                return "휴대폰 사용";
            case "drowsy":
                return "졸음";
            case "away":
                return "자리 이탈";
            default:
                return kind;
        }
    }

    // 종류별 차감: {"phone": 60, "drowsy": 0, "away": 30} -> "● 휴대폰 사용 0:01:00 · ● 자리 이탈 0:00:30"
    // ●는 시간 막대와 같은 색
    static CharSequence deducted(JSONObject d) {
        SpannableStringBuilder sb = new SpannableStringBuilder();
        for (String kind : new String[]{"phone", "drowsy", "away"}) {
            long sec = d == null ? 0 : d.optLong(kind, 0);
            if (sec > 0) {
                if (sb.length() > 0) {
                    sb.append("  ");
                }
                int at = sb.length();
                sb.append("●");
                sb.setSpan(new ForegroundColorSpan(TimelineBar.color(kind)), at, at + 1,
                        Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                // 줄이 바뀌어도 ●와 이름, 시간이 떨어지지 않도록 줄바꿈 없는 공백( )
                sb.append(" ").append(kindName(kind).replace(' ', ' ')).append(" ").append(hms(sec));
            }
        }
        return sb.length() > 0 ? sb : "차감 없음";
    }

    private class LoadDay extends AsyncTask<String, Void, JSONObject[]> {
        private String error;

        @Override
        protected void onPreExecute() {
            textStatus.setText("불러오는 중...");
        }

        @Override
        protected JSONObject[] doInBackground(String... dates) {
            try {
                String q = "?date=" + dates[0];
                JSONObject summary = new JSONObject(Api.get(siteUrl + "/api_root/sessions/summary/" + q, token));
                JSONArray list = new JSONArray(Api.get(siteUrl + "/api_root/sessions/" + q, token));
                return new JSONObject[]{summary, new JSONObject().put("list", list)};
            } catch (IOException | JSONException e) {
                error = e.getMessage();
                return null;
            }
        }

        @Override
        protected void onPostExecute(JSONObject[] result) {
            if (result == null) {
                if (error != null && error.contains("401")) {
                    showSetup("로그인이 풀렸습니다. 다시 연결해 주세요.");
                } else {
                    textStatus.setText("불러오기 실패: " + error + " · ↻로 다시 시도");
                }
                return;
            }
            cardSetup.setVisibility(View.GONE);
            JSONObject summary = result[0];
            textNet.setText(hms(summary.optLong("net_sec")));
            textBreakdown.setText(new SpannableStringBuilder("착석 " + hms(summary.optLong("seated_sec")) + "\n")
                    .append(deducted(summary.optJSONObject("deducted"))));

            JSONArray list = result[1].optJSONArray("list");
            listSessions.removeAllViews();
            int n = list == null ? 0 : list.length();
            boolean open = false;
            for (int i = 0; i < n; i++) {
                listSessions.addView(sessionRow(list.optJSONObject(i)));
                open |= list.optJSONObject(i).optBoolean("is_open");
            }
            if (n == 0) {
                textStatus.setText(isToday()
                        ? "아직 오늘 공부 기록이 없습니다. 노트북에서 detect.py를 켜고 자리에 앉으면 5초 뒤 자동으로 시작됩니다."
                        : "이 날의 세션이 없습니다");
            } else {
                textStatus.setText("세션 " + n + "개 · 누르면 차감 구간과 근거 캡처를 봅니다"
                        + (open ? " · 진행 중 (30초마다 갱신)" : ""));
            }
            if (open && isToday() && resumed) {
                handler.postDelayed(autoRefresh, REFRESH_MS);
            }
        }
    }

    // 세션 카드: 시간과 순공 / 시간 막대 / 종류별 차감
    private View sessionRow(JSONObject s) {
        boolean open = s.optBoolean("is_open");
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(12), dp(16), dp(12));
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(12));
        bg.setStroke(dp(1), open ? TimelineBar.COLOR_NET : 0x33888888);
        card.setBackground(bg);
        card.setForeground(selectable());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);
        card.setLayoutParams(lp);

        LinearLayout head = new LinearLayout(this);
        head.setGravity(Gravity.CENTER_VERTICAL);
        String end = open ? "진행 중" : clock(s.optString("ended_at")).substring(0, 5);
        TextView time = text(clock(s.optString("started_at")).substring(0, 5) + " ~ " + end, 15);
        time.setTypeface(Typeface.DEFAULT_BOLD);
        head.addView(time, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        TextView net = text("순공 " + hms(s.optLong("net_sec")) + "  ›", 15);
        net.setTypeface(Typeface.DEFAULT_BOLD);
        head.addView(net);
        card.addView(head);

        TimelineBar bar = new TimelineBar(this);
        bar.setData(s.optString("started_at"), open ? null : s.optString("ended_at"), s.optJSONArray("timeline"));
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        blp.topMargin = dp(8);
        blp.bottomMargin = dp(6);
        card.addView(bar, blp);

        TextView info = text("", 13);
        info.setText(new SpannableStringBuilder("착석 " + hms(s.optLong("seated_sec")) + "   ")
                .append(deducted(s.optJSONObject("deducted"))));
        card.addView(info);

        int id = s.optInt("id");
        card.setOnClickListener(v -> new LoadSession().execute(id));
        return card;
    }

    private android.graphics.drawable.Drawable selectable() {
        TypedValue bg = new TypedValue();
        getTheme().resolveAttribute(android.R.attr.selectableItemBackground, bg, true);
        return androidx.appcompat.content.res.AppCompatResources.getDrawable(this, bg.resourceId);
    }

    private class LoadSession extends AsyncTask<Integer, Void, JSONObject> {
        private String error;

        @Override
        protected JSONObject doInBackground(Integer... ids) {
            try {
                return new JSONObject(Api.get(siteUrl + "/api_root/sessions/" + ids[0] + "/", token));
            } catch (IOException | JSONException e) {
                error = e.getMessage();
                return null;
            }
        }

        @Override
        protected void onPostExecute(JSONObject s) {
            if (s == null) {
                textStatus.setText("세션을 불러오지 못했습니다: " + error);
                return;
            }
            StringBuilder sb = new StringBuilder();
            sb.append("시작 ").append(clock(s.optString("started_at"))).append("\n");
            sb.append("끝     ").append(s.optBoolean("is_open") ? "진행 중" : clock(s.optString("ended_at"))).append("\n");
            sb.append("착석 ").append(hms(s.optLong("seated_sec")))
                    .append("   순공 ").append(hms(s.optLong("net_sec")));
            if (!s.isNull("config_ver")) {
                sb.append("\n판정 설정 v").append(s.optInt("config_ver"));
            }

            LinearLayout box = new LinearLayout(SessionActivity.this);
            box.setOrientation(LinearLayout.VERTICAL);
            int pad = dp(20);
            box.setPadding(pad, dp(8), pad, 0);
            box.addView(text(sb.toString(), 15));

            JSONArray segs = s.optJSONArray("segments");
            TimelineBar bar = new TimelineBar(SessionActivity.this);
            bar.setData(s.optString("started_at"), s.optBoolean("is_open") ? null : s.optString("ended_at"), segs);
            LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            blp.topMargin = dp(12);
            box.addView(bar, blp);
            box.addView(text(TimelineBar.legend(), 12));
            int n = segs == null ? 0 : segs.length();
            box.addView(text(n == 0 ? "\n차감 구간 없음" : "\n차감 구간 " + n + "개 (근거 캡처가 있으면 눌러서 봅니다)", 13));
            for (int i = 0; i < n; i++) {
                box.addView(segmentRow(segs.optJSONObject(i)));
            }
            ScrollView scroll = new ScrollView(SessionActivity.this);
            scroll.addView(box);
            new AlertDialog.Builder(SessionActivity.this)
                    .setTitle("세션 #" + s.optInt("id"))
                    .setView(scroll)
                    .setPositiveButton("닫기", null)
                    .show();
        }
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    private TextView text(CharSequence value, int sp) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        return t;
    }

    // 구간 한 줄: "• 10:01:05 ~ 10:02:07  휴대폰 사용 62초  conf 0.82  [근거]"
    private View segmentRow(JSONObject g) {
        StringBuilder sb = new StringBuilder();
        sb.append(clock(g.optString("started_at"))).append(" ~ ")
                .append(clock(g.optString("ended_at"))).append("  ")
                .append(kindName(g.optString("kind"))).append(" ")
                .append(g.optLong("duration_sec")).append("초");
        if (!g.isNull("metric")) {
            // phone: cell phone 신뢰도 중앙값, drowsy: 박스 높이 / 기준 높이 h0 중앙값
            sb.append("drowsy".equals(g.optString("kind"))
                    ? String.format(Locale.ROOT, "  자세 높이 %.0f%%", g.optDouble("metric") * 100)
                    : String.format(Locale.ROOT, "  conf %.2f", g.optDouble("metric")));
        }
        if (g.optBoolean("dismissed")) {
            sb.append(" (교정됨, 차감 안 함)");
        }
        String image = g.isNull("evidence_image") ? "" : g.optString("evidence_image");
        if (!image.isEmpty()) {
            sb.append("  [근거 보기]");
        }
        TextView row = text("", 14);
        SpannableStringBuilder line = new SpannableStringBuilder("● ");   // 시간 막대와 같은 색
        line.setSpan(new ForegroundColorSpan(g.optBoolean("dismissed") ? 0x55888888
                : TimelineBar.color(g.optString("kind"))), 0, 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        row.setText(line.append(sb));
        row.setPadding(0, dp(8), 0, dp(8));
        if (!image.isEmpty()) {
            row.setBackground(selectable());
            row.setOnClickListener(v -> new LoadEvidence(sb.toString()).execute(image));
        }
        return row;
    }

    /** 근거 캡처 (Edge가 구간 끝에 올린 Image Blog 게시물의 이미지) */
    private class LoadEvidence extends AsyncTask<String, Void, Bitmap> {
        private final String caption;
        private String error;

        LoadEvidence(String caption) {
            this.caption = caption;
        }

        @Override
        protected Bitmap doInBackground(String... urls) {
            try {
                return Api.getBitmap(urls[0]);
            } catch (IOException e) {
                error = e.getMessage();
                return null;
            }
        }

        @Override
        protected void onPostExecute(Bitmap bitmap) {
            if (bitmap == null) {
                textStatus.setText("근거 캡처를 불러오지 못했습니다: " + error);
                return;
            }
            ImageView image = new ImageView(SessionActivity.this);
            image.setAdjustViewBounds(true);
            image.setImageBitmap(bitmap);
            image.setPadding(dp(8), dp(8), dp(8), 0);
            new AlertDialog.Builder(SessionActivity.this)
                    .setTitle("근거 캡처")
                    .setMessage(caption.replace("  [근거 보기]", "").substring(2))
                    .setView(image)
                    .setPositiveButton("닫기", null)
                    .show();
        }
    }
}
