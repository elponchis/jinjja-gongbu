package com.example.photoviewer;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.Locale;

/**
 * 세션 시간 막대: 세션 전체를 초록(순공)으로 그리고 차감 구간을 종류별 색으로 덮는다.
 * 교정된(dismissed) 구간은 차감하지 않으므로 그리지 않는다.
 */
public class TimelineBar extends View {

    static final int COLOR_NET = 0xFF66BB6A;
    static final int COLOR_PHONE = 0xFFEF5350;
    static final int COLOR_DROWSY = 0xFF42A5F5;
    static final int COLOR_AWAY = 0xFFBDBDBD;

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF rect = new RectF();
    private final Path clip = new Path();
    private long start;
    private long end;
    private float[][] parts = new float[0][];   // {시작 비율, 끝 비율}
    private int[] colors = new int[0];

    public TimelineBar(Context context) {
        super(context);
    }

    static int color(String kind) {
        switch (kind) {
            case "phone":
                return COLOR_PHONE;
            case "drowsy":
                return COLOR_DROWSY;
            case "away":
                return COLOR_AWAY;
            default:
                return COLOR_NET;
        }
    }

    /** 색 설명: "● 순공  ● 휴대폰 사용  ● 졸음  ● 자리 이탈" */
    static CharSequence legend() {
        android.text.SpannableStringBuilder sb = new android.text.SpannableStringBuilder();
        String[][] items = {{"net", "순공"}, {"phone", "휴대폰 사용"}, {"drowsy", "졸음"}, {"away", "자리 이탈"}};
        for (String[] it : items) {
            int at = sb.length();
            sb.append("● ").append(it[1]).append("   ");
            sb.setSpan(new android.text.style.ForegroundColorSpan(color(it[0])), at, at + 1,
                    android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return sb;
    }

    // 서버 시각은 모두 같은 시간대(+09:00)라 앞 19자리만 읽어 상대 위치를 계산한다
    static long millis(String iso) {
        if (iso == null || iso.length() < 19) {
            return 0;
        }
        try {
            return new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.ROOT).parse(iso.substring(0, 19)).getTime();
        } catch (ParseException e) {
            return 0;
        }
    }

    /** startIso ~ endIso 세션과 구간 목록(kind, started_at, ended_at, dismissed) */
    void setData(String startIso, String endIso, JSONArray segments) {
        start = millis(startIso);
        // 진행 중인 세션은 지금까지 (기기 시간대가 서버와 같은 한국 시간이라고 본다)
        long e = endIso == null || endIso.length() < 19 ? System.currentTimeMillis() : millis(endIso);
        end = Math.max(e, start + 1);
        int n = segments == null ? 0 : segments.length();
        parts = new float[n][];
        colors = new int[n];
        for (int i = 0; i < n; i++) {
            JSONObject g = segments.optJSONObject(i);
            if (g == null || g.optBoolean("dismissed")) {
                parts[i] = null;
                continue;
            }
            float a = (millis(g.optString("started_at")) - start) / (float) (end - start);
            float b = (millis(g.optString("ended_at")) - start) / (float) (end - start);
            parts[i] = new float[]{Math.max(0, a), Math.min(1, b)};
            colors[i] = color(g.optString("kind"));
        }
        invalidate();
    }

    @Override
    protected void onMeasure(int widthSpec, int heightSpec) {
        int h = (int) (10 * getResources().getDisplayMetrics().density);
        setMeasuredDimension(MeasureSpec.getSize(widthSpec), h);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        float w = getWidth();
        float h = getHeight();
        float r = h / 2;
        canvas.save();
        rect.set(0, 0, w, h);
        clip.reset();
        clip.addRoundRect(rect, r, r, Path.Direction.CW);
        canvas.clipPath(clip);
        paint.setColor(COLOR_NET);
        canvas.drawRect(rect, paint);
        for (int i = 0; i < parts.length; i++) {
            float[] p = parts[i];
            if (p == null) {
                continue;
            }
            paint.setColor(colors[i]);
            // 아주 짧은 구간도 보이도록 최소 2dp
            float x2 = Math.max(p[1] * w, p[0] * w + 2 * getResources().getDisplayMetrics().density);
            canvas.drawRect(p[0] * w, 0, x2, h, paint);
        }
        canvas.restore();
    }
}
