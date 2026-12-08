package com.example.photoviewer;

import android.graphics.Color;
import android.os.AsyncTask;
import android.os.Bundle;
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
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/**
 * F2 판정 설정 화면.
 * GET /api_root/config/ : Edge의 초기 설정(tools/calibrate.py)으로 서버가 산출한 값을 보여 준다.
 *   use_conf = (펜 오검출 conf 95퍼센타일 + 휴대폰 사용 conf 10퍼센타일) / 2
 *   등록 외형 = HSV 색 분포 144칸 (H 18칸 x S 8칸). 많은 색 6개를 색 띠로 그린다.
 */
public class CalibrationActivity extends AppCompatActivity {

    private static final int S_BINS = 8;     // 서버, Edge와 같은 색 분포 칸 수 (H 18 x S 8)
    private static final int TOP_COLORS = 6;

    private String siteUrl;
    private String token;

    private TextView textState;
    private TextView textTech;
    private TextView textDetail;
    private TextView textGuide;
    private LinearLayout swatchPhone;
    private LinearLayout swatchPen;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_calibration);

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.calibRoot), (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });

        textState = findViewById(R.id.textCalibState);
        textTech = findViewById(R.id.textCalibTech);
        findViewById(R.id.btnCalibMore).setOnClickListener(v -> {
            boolean show = textTech.getVisibility() != View.VISIBLE;
            textTech.setVisibility(show ? View.VISIBLE : View.GONE);
            ((android.widget.Button) v).setText(show ? "자세한 수치 접기 ▴" : "자세한 수치 보기 ▾");
        });
        textDetail = findViewById(R.id.textCalibDetail);
        textGuide = findViewById(R.id.textCalibGuide);
        swatchPhone = findViewById(R.id.swatchPhone);
        swatchPen = findViewById(R.id.swatchPen);

        findViewById(R.id.btnCalibBack).setOnClickListener(v -> finish());
        findViewById(R.id.btnCalibRefresh).setOnClickListener(v -> load());

        siteUrl = SettingsDialog.siteUrl(this);
        token = SettingsDialog.token(this);
        textGuide.setText("등록(다시 등록)하는 법\n"
                + "노트북의 Edge_System/yolov5 폴더에서 ..\\venv\\Scripts\\python.exe ..\\tools\\calibrate.py 를 실행하면\n"
                + "앉기, 펜으로 필기, 휴대폰 사용, 엎드리기, 자리 비우기를 10초씩 화면으로 안내합니다 (약 1분 30초).\n"
                + "카메라 위치, 앉는 거리, 휴대폰, 펜이 바뀌면 다시 등록하세요.");
        load();
    }

    private void load() {
        if (token.isEmpty()) {
            textState.setText("먼저 첫 화면의 [연결]에서 서버에 로그인하세요");
            return;
        }
        new LoadConfig().execute();
    }

    private static String num(JSONObject c, String key, String fmt) {
        return c.isNull(key) ? "-" : String.format(Locale.ROOT, fmt, c.optDouble(key));
    }

    private void show(JSONObject c) {
        boolean calibrated = c.optBoolean("calibrated");
        String at = c.optString("calibrated_at", "");
        textState.setText(calibrated
                ? "내 환경에 맞춰 등록됨" + (at.length() >= 16 ? "  (" + at.substring(5, 10).replace('-', '/') + " " + at.substring(11, 16) + ")" : "")
                : "아직 등록 전 · 기본값으로 판정합니다");

        boolean appearance = !c.isNull("hist_phone") && !c.isNull("hist_pen");
        StringBuilder sb = new StringBuilder();
        sb.append("휴대폰 사용\n");
        sb.append("· 휴대폰을 가로로 들고 보는 모습이 2초 넘게 이어지면 사용으로 보고 순공에서 뺍니다\n");
        sb.append("· 책상에 놓아 둔 휴대폰, 펜을 쥔 손은 빠지도록 기준을 정했습니다\n");
        sb.append("· 휴대폰을 내려놓고 5초가 지나면 끝납니다\n");
        sb.append("· 등록한 휴대폰 색과 비교: ").append(appearance ? "사용 중" : "등록 전이라 안 함").append("\n\n");
        sb.append("졸음\n");
        boolean lie = !c.isNull("lie_height");
        sb.append(lie ? "· 등록한 엎드린 자세에 가까운 채 거의 움직이지 않는 상태가 "
                        : "· 앉은 키가 평소의 60% 아래로 낮아진 채 거의 움직이지 않는 상태가 ")
                .append(minutes(c.optInt("drowsy_sec"))).append(" 이어지면 졸음으로 보고, 엎드린 때부터 뺍니다\n");
        sb.append("· 엎드려 얼굴이 가려져 사람이 안 보여도 계속 엎드린 것으로 봅니다\n");
        sb.append("· 고개를 숙여 필기하는 자세는 손과 머리가 움직여서 졸음이 아닙니다\n");
        sb.append("· 평소 앉은 키: ").append(c.isNull("base_height") ? "등록 전 (공부를 시작하고 첫 30초로 잽니다)" : "등록됨").append("\n");
        sb.append("· 엎드린 자세: ").append(lie ? "등록됨" : "등록 전 (평소의 60% 기준을 씁니다)").append("\n\n");
        sb.append("자리 이탈\n");
        sb.append("· 5초 넘게 자리를 비우면 비운 시간을 뺍니다\n");
        sb.append("· ").append(minutes(c.optInt("away_sec"))).append(" 넘게 비우면 공부를 끝낸 것으로 봅니다");
        // 항목 제목(휴대폰 사용, 졸음, 자리 이탈)은 굵게
        android.text.SpannableString detail = new android.text.SpannableString(sb.toString());
        for (String head : new String[]{"휴대폰 사용\n", "졸음\n", "자리 이탈\n"}) {
            int pos = sb.indexOf(head);
            if (pos >= 0) {
                detail.setSpan(new android.text.style.StyleSpan(android.graphics.Typeface.BOLD), pos,
                        pos + head.length() - 1, android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                detail.setSpan(new android.text.style.RelativeSizeSpan(1.1f), pos,
                        pos + head.length() - 1, android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
        }
        textDetail.setText(detail);

        JSONArray roi = c.optJSONArray("roi");
        StringBuilder t = new StringBuilder();
        t.append("휴대폰 판정 기준 use_conf  ").append(num(c, "use_conf", "%.3f")).append("\n");
        t.append("  = (펜 오검출 95% c_pen ").append(num(c, "c_pen", "%.3f"))
                .append(" + 휴대폰 10% c_use ").append(num(c, "c_use", "%.3f")).append(") / 2\n");
        t.append("  0.5 ~ 0.9로 제한, 샘플 펜 ").append(c.optInt("n_pen")).append("개 / 휴대폰 ").append(c.optInt("n_phone")).append("개\n");
        t.append("가로 박스  높이/폭 < ").append(num(c, "ar_max", "%.1f")).append("\n");
        t.append("사용 구간  3초 중 60% 이상 2초 → 시작, 20% 미만 5초 → 끝\n");
        t.append("좌석 영역  ").append(roi != null && roi.length() == 4
                ? String.format(Locale.ROOT, "가로 %.2f ~ %.2f", roi.optDouble(0), roi.optDouble(2))
                : "기본값 가로 0.20 ~ 0.80").append("\n");
        t.append("평소 앉은 키 h0  ").append(c.isNull("base_height") ? "자동" : num(c, "base_height", "%.2f")).append("\n");
        if (c.isNull("lie_height")) {
            t.append("졸음  높이 < 0.6 h0, 10초 움직임 < 대각선 5%, ").append(c.optInt("drowsy_sec")).append("초 / 0.8 h0로 2초면 끝\n");
        } else {
            t.append("엎드린 높이  ").append(num(c, "lie_height", "%.2f")).append("  conf ").append(num(c, "lie_conf", "%.2f")).append("\n");
            t.append("졸음  h0보다 엎드린 높이에 가깝고 10초 움직임 < 대각선 5%, ").append(c.optInt("drowsy_sec")).append("초\n");
        }
        t.append("설정 버전  v").append(c.optInt("version"));
        textTech.setText(t.toString());

        drawSwatch(swatchPhone, c.optJSONArray("hist_phone"));
        drawSwatch(swatchPen, c.optJSONArray("hist_pen"));
    }

    // 180 -> "3분", 90 -> "90초"
    private static String minutes(int sec) {
        return sec > 0 && sec % 60 == 0 ? (sec / 60) + "분" : sec + "초";
    }

    // 색 분포에서 많은 칸 TOP_COLORS개를 비율만큼의 폭으로 그린다. 칸 번호 = H칸 * 8 + S칸
    private void drawSwatch(LinearLayout row, JSONArray hist) {
        row.removeAllViews();
        if (hist == null) {
            TextView none = new TextView(this);
            none.setText("등록 전");
            none.setTextColor(0xFF616161);
            none.setContentDescription(row == swatchPhone ? "내 휴대폰 색 등록 전" : "내 펜 색 등록 전");
            row.addView(none);
            return;
        }
        List<int[]> bins = new ArrayList<>();   // {칸 번호, 값 x 1000}
        for (int i = 0; i < hist.length(); i++) {
            bins.add(new int[]{i, (int) Math.round(hist.optDouble(i) * 1000)});
        }
        Collections.sort(bins, (a, b) -> Integer.compare(b[1], a[1]));
        for (int k = 0; k < Math.min(TOP_COLORS, bins.size()); k++) {
            int[] bin = bins.get(k);
            if (bin[1] <= 0) {
                break;
            }
            float hue = (bin[0] / S_BINS + 0.5f) * 20f;              // OpenCV H(0~180) 10단위 -> 0~360도
            float sat = (bin[0] % S_BINS + 0.5f) / S_BINS;
            View chip = new View(this);
            chip.setBackgroundColor(Color.HSVToColor(new float[]{hue, sat, 0.85f}));
            row.addView(chip, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, bin[1]));
        }
    }

    private class LoadConfig extends AsyncTask<Void, Void, JSONObject> {
        private String error;

        @Override
        protected void onPreExecute() {
            textState.setText("불러오는 중...");
        }

        @Override
        protected JSONObject doInBackground(Void... v) {
            try {
                return new JSONObject(Api.get(siteUrl + "/api_root/config/", token));
            } catch (IOException | JSONException e) {
                error = e.getMessage();
                return null;
            }
        }

        @Override
        protected void onPostExecute(JSONObject c) {
            if (c == null) {
                textState.setText("불러오기 실패: " + error);
                return;
            }
            show(c);
        }
    }
}
