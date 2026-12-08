package com.example.photoviewer;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.io.OutputStream;
import java.net.URL;
import java.net.URLEncoder;

import org.json.JSONException;
import org.json.JSONObject;

/** 서버 API 호출 (로그인, 목록, 획득)과 이미지 받기. 백그라운드 스레드에서만 부른다. */
public final class Api {

    private Api() {
    }

    // 아이디와 비밀번호로 API 토큰을 받는다 (POST /api-token-auth/). 비밀번호는 저장하지 않는다
    public static String login(String baseUrl, String username, String password) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(baseUrl + "/api-token-auth/").openConnection();
        try {
            byte[] body = ("username=" + URLEncoder.encode(username, "UTF-8")
                    + "&password=" + URLEncoder.encode(password, "UTF-8")).getBytes("UTF-8");
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(8000);
            conn.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
            conn.setRequestProperty("Accept", "application/json");
            try (OutputStream os = conn.getOutputStream()) {
                os.write(body);
            }
            int code = conn.getResponseCode();
            if (code == HttpURLConnection.HTTP_BAD_REQUEST) {
                throw new IOException("아이디 또는 비밀번호가 맞지 않습니다");
            }
            if (code != HttpURLConnection.HTTP_OK) {
                throw new IOException("서버 응답 " + code);
            }
            try (InputStream is = conn.getInputStream()) {
                BufferedReader reader = new BufferedReader(new InputStreamReader(is, "UTF-8"));
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
                return new JSONObject(sb.toString()).getString("token");
            } catch (JSONException e) {
                throw new IOException("토큰 응답을 읽을 수 없습니다");
            }
        } finally {
            conn.disconnect();
        }
    }

    // 토큰을 붙여 GET 요청을 보내고 응답 본문을 문자열로 돌려준다. 200이 아니면 IOException
    public static String get(String apiUrl, String token) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(apiUrl).openConnection();
        try {
            conn.setRequestProperty("Authorization", "Token " + token);
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(5000);

            int code = conn.getResponseCode();
            if (code == HttpURLConnection.HTTP_UNAUTHORIZED) {
                throw new IOException("인증 실패 (401): 설정에서 다시 로그인하세요");
            }
            if (code != HttpURLConnection.HTTP_OK) {
                throw new IOException("서버 응답 " + code);
            }
            try (InputStream is = conn.getInputStream()) {
                BufferedReader reader = new BufferedReader(new InputStreamReader(is, "UTF-8"));
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
                return sb.toString();
            }
        } finally {
            conn.disconnect();
        }
    }

    // 이미지 주소에서 Bitmap을 받는다 (근거 캡처 등). 실패하면 IOException
    public static Bitmap getBitmap(String imageUrl) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(imageUrl).openConnection();
        try {
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(5000);
            try (InputStream is = conn.getInputStream()) {
                Bitmap bitmap = BitmapFactory.decodeStream(is);
                if (bitmap == null) {
                    throw new IOException("이미지를 읽을 수 없습니다");
                }
                return bitmap;
            }
        } finally {
            conn.disconnect();
        }
    }
}
