package com.example.photoviewer;

import android.app.AlertDialog;
import android.os.AsyncTask;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.View;
import android.widget.LinearLayout;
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
                    .append("   순공 ").append(hms(s.optLong("net_sec"))).append("\n\n");

            JSONArray segs = s.optJSONArray("segments");
            if (segs == null || segs.length() == 0) {
                sb.append("차감 구간 없음");
            } else {
                sb.append("차감 구간 ").append(segs.length()).append("개\n");
                for (int i = 0; i < segs.length(); i++) {
                    JSONObject g = segs.optJSONObject(i);
                    sb.append("• ").append(clock(g.optString("started_at"))).append(" ~ ")
                            .append(clock(g.optString("ended_at"))).append("  ")
                            .append(kindName(g.optString("kind"))).append(" ")
                            .append(g.optLong("duration_sec")).append("초");
                    if (g.optBoolean("dismissed")) {
                        sb.append(" (교정됨, 차감 안 함)");
                    }
                    sb.append("\n");
                }
            }
            new AlertDialog.Builder(SessionActivity.this)
                    .setTitle("세션 #" + s.optInt("id"))
                    .setMessage(sb.toString())
                    .setPositiveButton("닫기", null)
                    .show();
        }
    }
}
