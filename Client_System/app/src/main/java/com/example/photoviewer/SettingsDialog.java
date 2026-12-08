package com.example.photoviewer;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;

/**
 * 서버 연결 창. 순공 화면과 게시물 화면이 같이 쓴다.
 * 서버를 고르고 아이디, 비밀번호로 로그인하면 API 토큰을 받아 저장한다 (비밀번호는 저장하지 않는다).
 * 저장 전에 목록 API를 한 번 불러 연결과 인증을 확인하고, 실패하면 창을 닫지 않고 이유를 보여 준다.
 */
public final class SettingsDialog {

    static final String PREFS = "photoviewer_prefs";
    static final String KEY_URL = "site_url";
    static final String KEY_TOKEN = "token";
    static final String KEY_USERNAME = "username";
    static final String CLOUD_URL = "https://elponchis.pythonanywhere.com";
    static final String LOCAL_URL = "http://127.0.0.1:8000";   // 실제 휴대폰은 adb reverse tcp:8000 tcp:8000

    private SettingsDialog() {
    }

    static String siteUrl(Activity a) {
        return a.getSharedPreferences(PREFS, Activity.MODE_PRIVATE).getString(KEY_URL, CLOUD_URL);
    }

    static String token(Activity a) {
        return a.getSharedPreferences(PREFS, Activity.MODE_PRIVATE).getString(KEY_TOKEN, "");
    }

    /** onSaved: 연결을 확인하고 저장한 뒤 화면을 다시 불러오는 일 */
    static void show(Activity activity, Runnable onSaved) {
        SharedPreferences prefs = activity.getSharedPreferences(PREFS, Activity.MODE_PRIVATE);
        View form = activity.getLayoutInflater().inflate(R.layout.dialog_settings, null);
        EditText editUrl = form.findViewById(R.id.editUrl);
        EditText editUser = form.findViewById(R.id.editUsername);
        EditText editPassword = form.findViewById(R.id.editPassword);
        CheckBox checkDirect = form.findViewById(R.id.checkTokenDirect);
        EditText editToken = form.findViewById(R.id.editToken);
        TextView state = form.findViewById(R.id.textSettingsState);

        editUrl.setText(siteUrl(activity));
        editUser.setText(prefs.getString(KEY_USERNAME, ""));
        String saved = prefs.getString(KEY_TOKEN, "");
        state.setText(saved.isEmpty() ? "아직 연결 전입니다" : "연결됨 · 아이디와 비밀번호를 넣으면 다시 로그인합니다");
        form.findViewById(R.id.btnPresetCloud).setOnClickListener(b -> editUrl.setText(CLOUD_URL));
        form.findViewById(R.id.btnPresetLocal).setOnClickListener(b -> editUrl.setText(LOCAL_URL));
        checkDirect.setOnCheckedChangeListener((b, on) -> {
            editToken.setVisibility(on ? View.VISIBLE : View.GONE);
            editPassword.setVisibility(on ? View.GONE : View.VISIBLE);
            editUser.setVisibility(on ? View.GONE : View.VISIBLE);
        });

        AlertDialog dialog = new AlertDialog.Builder(activity)
                .setTitle("서버 연결")
                .setView(form)
                .setPositiveButton("연결", null)   // 확인이 끝날 때까지 창을 닫지 않으려고 아래에서 직접 처리
                .setNegativeButton("취소", null)
                .create();
        dialog.setOnShowListener(d -> {
            Button ok = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            ok.setOnClickListener(v -> {
                String url = editUrl.getText().toString().trim();
                while (url.endsWith("/")) {
                    url = url.substring(0, url.length() - 1);
                }
                String user = editUser.getText().toString().trim();
                String password = editPassword.getText().toString();
                String direct = editToken.getText().toString().trim();
                boolean useDirect = checkDirect.isChecked();
                if (url.isEmpty()) {
                    fail(state, "서버 주소를 입력하세요");
                    return;
                }
                if (useDirect ? direct.isEmpty() : (password.isEmpty() && saved.isEmpty())) {
                    fail(state, useDirect ? "토큰을 입력하세요" : "아이디와 비밀번호를 입력하세요");
                    return;
                }
                ok.setEnabled(false);
                state.setTextColor(Color.GRAY);
                state.setText("연결 확인 중...");
                final String base = url;
                Handler main = new Handler(Looper.getMainLooper());
                new Thread(() -> {
                    try {
                        // 비밀번호를 넣었으면 새로 로그인, 아니면 직접 넣은 토큰이나 저장된 토큰을 쓴다
                        String tok = useDirect ? direct
                                : !password.isEmpty() ? Api.login(base, user, password) : saved;
                        Api.get(base + "/api_root/images/?size=1", tok);   // 연결과 인증 확인
                        main.post(() -> {
                            prefs.edit().putString(KEY_URL, base).putString(KEY_TOKEN, tok)
                                    .putString(KEY_USERNAME, useDirect ? prefs.getString(KEY_USERNAME, "") : user)
                                    .apply();
                            dialog.dismiss();
                            Toast.makeText(activity, "연결되었습니다", Toast.LENGTH_SHORT).show();
                            onSaved.run();
                        });
                    } catch (IOException e) {
                        main.post(() -> {
                            ok.setEnabled(true);
                            fail(state, "연결 실패: " + e.getMessage());
                        });
                    }
                }).start();
            });
        });
        dialog.show();
    }

    private static void fail(TextView state, String msg) {
        state.setTextColor(0xFFD32F2F);
        state.setText(msg);
    }
}
