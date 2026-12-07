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

    private static final String PREFS = "photoviewer_prefs";
    private static final int S_BINS = 8;     // 서버, Edge와 같은 색 분포 칸 수 (H 18 x S 8)
    private static final int TOP_COLORS = 6;

    private String siteUrl;
    private String token;

    private TextView textState;
    private TextView textUseConf;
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
        textUseConf = findViewById(R.id.textUseConf);
        textDetail = findViewById(R.id.textCalibDetail);
        textGuide = findViewById(R.id.textCalibGuide);
        swatchPhone = findViewById(R.id.swatchPhone);
        swatchPen = findViewById(R.id.swatchPen);

        findViewById(R.id.btnCalibBack).setOnClickListener(v -> finish());
        findViewById(R.id.btnCalibRefresh).setOnClickListener(v -> load());

        siteUrl = getSharedPreferences(PREFS, MODE_PRIVATE).getString("site_url", "");
        token = getSharedPreferences(PREFS, MODE_PRIVATE).getString("token", "");
        textGuide.setText("다시 맞추려면 노트북에서 Edge_System/yolov5 폴더로 가서\n"
                + "..\\venv\\Scripts\\python.exe ..\\tools\\calibrate.py 를 실행합니다.\n"
                + "앉기, 펜으로 필기, 휴대폰 사용, 자리 비우기를 10초씩 안내합니다.\n"
                + "카메라 위치나 휴대폰, 펜이 바뀌면 다시 하는 것이 좋습니다.");
        load();
    }

    private void load() {
        if (token.isEmpty()) {
            textState.setText("설정에서 API 토큰을 입력하세요");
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
                ? "캘리브레이션 완료 · v" + c.optInt("version")
                + (at.length() >= 16 ? " · " + at.substring(0, 10) + " " + at.substring(11, 16) : "")
                : "아직 캘리브레이션 전 (기본값 사용)");
        textUseConf.setText(num(c, "use_conf", "%.3f"));

        StringBuilder sb = new StringBuilder();
        sb.append("산출 근거\n");
        sb.append("  펜 오검출 신뢰도 상위(95%) c_pen  ").append(num(c, "c_pen", "%.3f")).append("\n");
        sb.append("  휴대폰 사용 신뢰도 하위(10%) c_use  ").append(num(c, "c_use", "%.3f")).append("\n");
        sb.append("  기준 = 두 값의 중간, 0.5 ~ 0.9로 제한\n");
        sb.append("  샘플: 펜 ").append(c.optInt("n_pen")).append("개, 휴대폰 ").append(c.optInt("n_phone")).append("개\n\n");
        sb.append("사용 후보 조건 (프레임마다)\n");
        sb.append("  cell phone 박스가 가로 (높이/폭 < ").append(num(c, "ar_max", "%.1f")).append(")\n");
        sb.append("  신뢰도 >= ").append(num(c, "use_conf", "%.3f")).append("\n");
        boolean appearance = !c.isNull("hist_phone") && !c.isNull("hist_pen");
        sb.append("  등록한 휴대폰과 더 닮음: ").append(appearance ? "사용" : "등록 전이라 안 씀").append("\n");
        sb.append("  3초 중 60% 이상이 2초 이어지면 사용 시작, 20% 미만이 5초면 종료\n\n");

        JSONArray roi = c.optJSONArray("roi");
        sb.append("좌석 영역  ");
        sb.append(roi != null && roi.length() == 4
                ? String.format(Locale.ROOT, "가로 %.2f ~ %.2f", roi.optDouble(0), roi.optDouble(2))
                : "기본값 (가로 0.20 ~ 0.80)");
        sb.append("\n기준 자세 높이 h0  ").append(c.isNull("base_height")
                ? "등록 전 (세션 첫 30초로 자동)" : num(c, "base_height", "%.2f"));
        sb.append("\n졸음  높이 < 0.6 x h0, 10초간 움직임 < 대각선의 5%가 ")
                .append(c.optInt("drowsy_sec")).append("초 이어지면 (0.8 x h0로 돌아오면 끝)");
        sb.append("\n자리 이탈 ").append(c.optInt("away_sec")).append("초 이상이면 세션 종료");
        textDetail.setText(sb.toString());

        drawSwatch(swatchPhone, c.optJSONArray("hist_phone"));
        drawSwatch(swatchPen, c.optJSONArray("hist_pen"));
    }

    // 색 분포에서 많은 칸 TOP_COLORS개를 비율만큼의 폭으로 그린다. 칸 번호 = H칸 * 8 + S칸
    private void drawSwatch(LinearLayout row, JSONArray hist) {
        row.removeAllViews();
        if (hist == null) {
            TextView none = new TextView(this);
            none.setText("등록 전");
            none.setTextColor(Color.GRAY);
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
