package com.example.photoviewer;

import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.AsyncTask;
import android.os.Bundle;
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
 */
public class SessionActivity extends AppCompatActivity {

    private static final String PREFS = "photoviewer_prefs";

    private String siteUrl;
    private String token;
    private final Calendar day = Calendar.getInstance();

    private TextView textDay;
    private TextView textNet;
    private TextView textBreakdown;
    private TextView textStatus;
    private LinearLayout listSessions;

    private LoadDay taskDay;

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

        findViewById(R.id.btnBack).setOnClickListener(v -> finish());
        findViewById(R.id.btnPrevDay).setOnClickListener(v -> moveDay(-1));
        findViewById(R.id.btnNextDay).setOnClickListener(v -> moveDay(1));
        findViewById(R.id.btnRefresh).setOnClickListener(v -> load());
        findViewById(R.id.btnCalibration).setOnClickListener(
                v -> startActivity(new Intent(this, CalibrationActivity.class)));

        siteUrl = getSharedPreferences(PREFS, MODE_PRIVATE).getString("site_url", "");
        token = getSharedPreferences(PREFS, MODE_PRIVATE).getString("token", "");
    }

    @Override
    protected void onResume() {
        super.onResume();
        load();   // 화면으로 돌아올 때마다 진행 중 세션 시간을 새로 받는다
    }

    private void moveDay(int delta) {
        day.add(Calendar.DAY_OF_MONTH, delta);
        load();
    }

    private String dayText() {
        return String.format(Locale.ROOT, "%04d-%02d-%02d", day.get(Calendar.YEAR),
                day.get(Calendar.MONTH) + 1, day.get(Calendar.DAY_OF_MONTH));
    }

    private void load() {
        textDay.setText(dayText());
        if (token.isEmpty()) {
            textStatus.setText("설정에서 API 토큰을 입력하세요");
            return;
        }
        if (taskDay != null) {
            taskDay.cancel(true);
        }
        taskDay = new LoadDay();
        taskDay.execute(dayText());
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

    // 종류별 차감: {"phone": 60, "drowsy": 0, "away": 30} -> "휴대폰 사용 0:01:00 · 자리 이탈 0:00:30"
    static String deducted(JSONObject d) {
        StringBuilder sb = new StringBuilder();
        for (String kind : new String[]{"phone", "drowsy", "away"}) {
            long sec = d.optLong(kind, 0);
            if (sec > 0) {
                sb.append(sb.length() > 0 ? " · " : "").append(kindName(kind)).append(" ").append(hms(sec));
            }
        }
        return sb.length() > 0 ? sb.toString() : "차감 없음";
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
                textStatus.setText("불러오기 실패: " + error);
                return;
            }
            JSONObject summary = result[0];
            textNet.setText(hms(summary.optLong("net_sec")));
            textBreakdown.setText("착석 " + hms(summary.optLong("seated_sec")) + "\n"
                    + deducted(summary.optJSONObject("deducted") != null
                    ? summary.optJSONObject("deducted") : new JSONObject()));

            JSONArray list = result[1].optJSONArray("list");
            listSessions.removeAllViews();
            int n = list == null ? 0 : list.length();
            textStatus.setText(n == 0 ? "이 날의 세션이 없습니다" : "세션 " + n + "개 (누르면 구간을 봅니다)");
            for (int i = 0; i < n; i++) {
                listSessions.addView(sessionRow(list.optJSONObject(i)));
            }
        }
    }

    private View sessionRow(JSONObject s) {
        TextView row = new TextView(this);
        String end = s.optBoolean("is_open") ? "진행 중" : clock(s.optString("ended_at")).substring(0, 5);
        row.setText(clock(s.optString("started_at")).substring(0, 5) + " ~ " + end
                + "\n순공 " + hms(s.optLong("net_sec")) + "  (착석 " + hms(s.optLong("seated_sec")) + ")"
                + "\n" + deducted(s.optJSONObject("deducted") != null ? s.optJSONObject("deducted") : new JSONObject()));
        row.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        int pad = (int) (12 * getResources().getDisplayMetrics().density);
        row.setPadding(pad, pad, pad, pad);
        TypedValue bg = new TypedValue();
        getTheme().resolveAttribute(android.R.attr.selectableItemBackground, bg, true);
        row.setBackgroundResource(bg.resourceId);
        int id = s.optInt("id");
        row.setOnClickListener(v -> new LoadSession().execute(id));
        return row;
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

    private TextView text(String value, int sp) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        return t;
    }

    // 구간 한 줄: "• 10:01:05 ~ 10:02:07  휴대폰 사용 62초  conf 0.82  [근거]"
    private View segmentRow(JSONObject g) {
        StringBuilder sb = new StringBuilder();
        sb.append("• ").append(clock(g.optString("started_at"))).append(" ~ ")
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
        TextView row = text(sb.toString(), 14);
        row.setPadding(0, dp(8), 0, dp(8));
        if (!image.isEmpty()) {
            TypedValue bg = new TypedValue();
            getTheme().resolveAttribute(android.R.attr.selectableItemBackground, bg, true);
            row.setBackgroundResource(bg.resourceId);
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
