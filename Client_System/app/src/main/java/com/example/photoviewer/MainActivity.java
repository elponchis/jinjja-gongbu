package com.example.photoviewer;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.app.Dialog;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.AsyncTask;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Date;
import java.util.List;
import java.util.Locale;

public class MainActivity extends AppCompatActivity {

    private static final String PREFS = "photoviewer_prefs";
    private static final String KEY_URL = "site_url";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_AUTHOR = "author_name";

    private static final String LOCAL_URL = "http://10.0.2.2:8000";
    private static final String CLOUD_URL = "https://elponchis.pythonanywhere.com";

    // 3.2 이미지 목록, 획득 API (서버 2-4)
    private static final String IMAGES_API = "/api_root/images/";

    private TextView textView;
    private TextView textServer;
    private ProgressBar progressBar;
    private RecyclerView recyclerView;
    private SwipeRefreshLayout swipeRefresh;
    private EditText editSearch;
    private Button btnDate;
    private LinearLayout layoutAuthorFilter;
    private TextView textAuthorFilter;

    // 서버가 조건(q, date, author)으로 걸러 준 목록. 페이지를 더 받으면 뒤에 붙인다
    private final List<PostItem> postList = new ArrayList<>();
    private String authorFilter = null;
    private String dateFilter = null;      // YYYY-MM-DD, null이면 전체
    private String nextUrl = null;         // 다음 페이지 주소 (목록 응답의 next)
    private int totalCount = 0;            // 조건에 맞는 전체 개수 (목록 응답의 count)
    private ImageAdapter adapter;

    private String siteUrl;
    private String token;
    private String authorName;

    private Uri pickedImageUri;
    private ImageView dialogPreview;
    private TextView dialogFileName;
    private ActivityResultLauncher<String> imagePicker;

    private CloadImage taskDownload;
    private PutPost taskUpload;
    private GetDetail taskDetail;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        // targetSdk 35 이상은 edge-to-edge가 강제되어 상태바·내비게이션바와 겹치지 않게 패딩을 준다
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main), (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });

        textView = findViewById(R.id.textView);
        textServer = findViewById(R.id.textServer);
        progressBar = findViewById(R.id.progressBar);
        recyclerView = findViewById(R.id.recyclerView);
        swipeRefresh = findViewById(R.id.swipeRefresh);
        editSearch = findViewById(R.id.editSearch);
        btnDate = findViewById(R.id.btnDate);
        layoutAuthorFilter = findViewById(R.id.layoutAuthorFilter);
        textAuthorFilter = findViewById(R.id.textAuthorFilter);

        adapter = new ImageAdapter(postList, this::showDetail,
                item -> setAuthorFilter(item.getAuthor()));
        LinearLayoutManager layoutManager = new LinearLayoutManager(this);
        recyclerView.setLayoutManager(layoutManager);
        recyclerView.setAdapter(adapter);

        // 목록 끝까지 내리면 다음 페이지를 받는다
        recyclerView.addOnScrollListener(new RecyclerView.OnScrollListener() {
            @Override
            public void onScrolled(@NonNull RecyclerView rv, int dx, int dy) {
                if (dy > 0 && !rv.canScrollVertically(1)) {
                    loadNextPage();
                }
            }
        });

        swipeRefresh.setOnRefreshListener(() -> onClickDownload(null));

        // 검색어는 키보드의 검색 버튼을 누를 때 서버로 보낸다. 지우면 전체 목록으로 돌아간다
        editSearch.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {
            }

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {
            }

            @Override
            public void afterTextChanged(Editable s) {
                if (s.length() == 0 && !postList.isEmpty()) {
                    onClickDownload(null);
                }
            }
        });
        editSearch.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_SEARCH) {
                hideKeyboard();
                onClickDownload(null);
                return true;
            }
            return false;
        });
        btnDate.setOnClickListener(v -> pickDate());
        findViewById(R.id.btnClearAuthor).setOnClickListener(v -> setAuthorFilter(null));

        imagePicker = registerForActivityResult(
                new ActivityResultContracts.GetContent(),
                uri -> {
                    if (uri == null) {
                        return;
                    }
                    pickedImageUri = uri;
                    if (dialogPreview != null) {
                        dialogPreview.setImageURI(uri);
                    }
                    if (dialogFileName != null) {
                        dialogFileName.setText(displayName(uri));
                    }
                });

        loadSettings();
    }

    private void loadSettings() {
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        siteUrl = prefs.getString(KEY_URL, LOCAL_URL);
        token = prefs.getString(KEY_TOKEN, "");
        authorName = prefs.getString(KEY_AUTHOR, "");
        textServer.setText(siteUrl);
    }

    private void saveSettings(String url, String newToken) {
        getSharedPreferences(PREFS, MODE_PRIVATE)
                .edit()
                .putString(KEY_URL, url)
                .putString(KEY_TOKEN, newToken)
                .apply();
        loadSettings();
    }

    private void saveAuthor(String author) {
        authorName = author;
        getSharedPreferences(PREFS, MODE_PRIVATE)
                .edit()
                .putString(KEY_AUTHOR, author)
                .apply();
    }

    // 목록 API 주소: 화면의 조건을 쿼리로 붙인다
    //   /api_root/images/?q=제목&date=YYYY-MM-DD&author=이름
    private String listUrl() {
        Uri.Builder b = Uri.parse(siteUrl + IMAGES_API).buildUpon();
        String query = editSearch.getText().toString().trim();
        if (!query.isEmpty()) {
            b.appendQueryParameter("q", query);
        }
        if (dateFilter != null) {
            b.appendQueryParameter("date", dateFilter);
        }
        if (authorFilter != null) {
            b.appendQueryParameter("author", authorFilter);
        }
        return b.build().toString();
    }

    // 동기화 버튼: 조건에 맞는 첫 페이지부터 다시 받는다
    public void onClickDownload(View v) {
        if (token.isEmpty()) {
            swipeRefresh.setRefreshing(false);
            textView.setText("설정에서 API 토큰을 입력하세요 (목록 API는 인증이 필요합니다)");
            return;
        }
        if (taskDownload != null && taskDownload.getStatus() == AsyncTask.Status.RUNNING) {
            taskDownload.cancel(true);
        }

        taskDownload = new CloadImage(false);
        taskDownload.execute(listUrl());
    }

    // 다음 페이지: 서버가 준 next 주소를 그대로 따라간다
    private void loadNextPage() {
        if (nextUrl == null) {
            return;
        }
        if (taskDownload != null && taskDownload.getStatus() == AsyncTask.Status.RUNNING) {
            return;
        }
        taskDownload = new CloadImage(true);
        taskDownload.execute(nextUrl);
    }

    // 날짜 버튼: 고른 날짜의 이미지만 받는다. "전체"를 누르면 날짜 조건을 없앤다
    private void pickDate() {
        Calendar cal = Calendar.getInstance();
        DatePickerDialog dialog = new DatePickerDialog(this, (view, y, m, d) -> {
            dateFilter = String.format(Locale.ROOT, "%04d-%02d-%02d", y, m + 1, d);
            btnDate.setText(dateFilter);
            onClickDownload(null);
        }, cal.get(Calendar.YEAR), cal.get(Calendar.MONTH), cal.get(Calendar.DAY_OF_MONTH));
        dialog.setButton(DialogInterface.BUTTON_NEUTRAL, "전체", (d, w) -> {
            dateFilter = null;
            btnDate.setText("날짜: 전체");
            onClickDownload(null);
        });
        dialog.show();
    }

    // 새로운 이미지 게시 버튼
    public void onClickUpload(View v) {
        pickedImageUri = null;

        View form = getLayoutInflater().inflate(R.layout.dialog_upload, null);
        EditText editAuthor = form.findViewById(R.id.editAuthor);
        EditText editTitle = form.findViewById(R.id.editTitle);
        EditText editText = form.findViewById(R.id.editText);
        Button btnPick = form.findViewById(R.id.btnPickImage);
        dialogPreview = form.findViewById(R.id.imagePreview);
        dialogFileName = form.findViewById(R.id.textFileName);

        editAuthor.setText(authorName);
        btnPick.setOnClickListener(b -> imagePicker.launch("image/*"));

        new AlertDialog.Builder(this)
                .setTitle("새로운 이미지 게시")
                .setView(form)
                .setPositiveButton("게시", (d, w) -> {
                    String author = editAuthor.getText().toString().trim();
                    String title = editTitle.getText().toString().trim();
                    String body = editText.getText().toString().trim();

                    if (author.isEmpty()) {
                        toast("작성자를 입력하세요");
                        return;
                    }
                    if (title.isEmpty()) {
                        toast("제목을 입력하세요");
                        return;
                    }
                    if (pickedImageUri == null) {
                        toast("이미지를 선택하세요");
                        return;
                    }
                    if (token.isEmpty()) {
                        toast("설정에서 API 토큰을 입력하세요");
                        return;
                    }

                    saveAuthor(author);
                    taskUpload = new PutPost(pickedImageUri);
                    taskUpload.execute(title, body, author);
                })
                .setNegativeButton("취소", null)
                .setOnDismissListener(d -> {
                    dialogPreview = null;
                    dialogFileName = null;
                })
                .show();
    }

    // 설정 버튼
    public void onClickSettings(View v) {
        View form = getLayoutInflater().inflate(R.layout.dialog_settings, null);
        EditText editUrl = form.findViewById(R.id.editUrl);
        EditText editToken = form.findViewById(R.id.editToken);

        editUrl.setText(siteUrl);
        editToken.setText(token);

        form.findViewById(R.id.btnPresetLocal)
                .setOnClickListener(b -> editUrl.setText(LOCAL_URL));
        form.findViewById(R.id.btnPresetCloud)
                .setOnClickListener(b -> editUrl.setText(CLOUD_URL));

        new AlertDialog.Builder(this)
                .setTitle("서버 설정")
                .setView(form)
                .setPositiveButton("저장", (d, w) -> {
                    String url = editUrl.getText().toString().trim();
                    if (url.endsWith("/")) {
                        url = url.substring(0, url.length() - 1);
                    }
                    saveSettings(url, editToken.getText().toString().trim());
                    toast("저장되었습니다");
                })
                .setNegativeButton("취소", null)
                .show();
    }

    // 상세 보기: 목록에서 받은 사진을 먼저 보여 주고, 본문과 크기 정보는 획득 API로 받아 채운다
    private void showDetail(PostItem item) {
        Dialog dialog = new Dialog(this, R.style.Theme_PhotoViewer);
        dialog.setContentView(R.layout.dialog_detail);

        View root = dialog.findViewById(R.id.detailRoot);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });

        ((TextView) dialog.findViewById(R.id.textDetailTitle)).setText(item.getTitle());
        ((TextView) dialog.findViewById(R.id.textDetailDate)).setText(item.getPublishedDate());
        ((ImageView) dialog.findViewById(R.id.imageDetail)).setImageBitmap(item.getImage());
        TextView body = dialog.findViewById(R.id.textDetailBody);
        TextView meta = dialog.findViewById(R.id.textDetailMeta);
        body.setText("불러오는 중...");

        TextView author = dialog.findViewById(R.id.textDetailAuthor);
        author.setText(item.getAuthor());
        author.setOnClickListener(v -> {
            dialog.dismiss();
            setAuthorFilter(item.getAuthor());
        });

        dialog.findViewById(R.id.btnDetailBack).setOnClickListener(v -> dialog.dismiss());
        dialog.setOnDismissListener(d -> {
            if (taskDetail != null) {
                taskDetail.cancel(true);
            }
        });
        dialog.show();

        if (taskDetail != null) {
            taskDetail.cancel(true);
        }
        taskDetail = new GetDetail(body, meta);
        taskDetail.execute(siteUrl + IMAGES_API + item.getId() + "/");
    }

    private void setAuthorFilter(String author) {
        authorFilter = author;
        if (authorFilter != null) {
            layoutAuthorFilter.setVisibility(View.VISIBLE);
            textAuthorFilter.setText(authorFilter + "님의 글");
        } else {
            layoutAuthorFilter.setVisibility(View.GONE);
        }
        onClickDownload(null);
    }

    private void updateStatus() {
        if (postList.isEmpty()) {
            textView.setText("조건에 맞는 이미지가 없습니다.");
        } else {
            textView.setText("전체 " + totalCount + "개 중 " + postList.size() + "개 불러옴"
                    + (nextUrl != null ? " (아래로 내리면 더 불러옵니다)" : ""));
        }
        if (authorFilter != null) {
            textAuthorFilter.setText(authorFilter + "님의 글 (" + totalCount + "개)");
        }
    }

    private void hideKeyboard() {
        InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        imm.hideSoftInputFromWindow(editSearch.getWindowToken(), 0);
        editSearch.clearFocus();
    }

    private String displayName(Uri uri) {
        try (Cursor c = getContentResolver().query(uri,
                new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                return c.getString(0);
            }
        }
        return uri.getLastPathSegment();
    }

    private void toast(String message) {
        Toast.makeText(getApplicationContext(), message, Toast.LENGTH_LONG).show();
    }

    // 토큰을 붙여 GET 요청을 보내고 응답 본문을 문자열로 돌려준다. 200이 아니면 IOException
    private String httpGet(String apiUrl) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(apiUrl).openConnection();
        try {
            conn.setRequestProperty("Authorization", "Token " + token);
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(5000);

            int code = conn.getResponseCode();
            if (code == HttpURLConnection.HTTP_UNAUTHORIZED) {
                throw new IOException("인증 실패 (401): 설정의 API 토큰을 확인하세요");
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

    // 목록 API 호출: {count, next, previous, results[]} 를 받아 사진까지 내려받는다
    private class CloadImage extends AsyncTask<String, Integer, List<PostItem>> {

        private final boolean append;     // true면 다음 페이지 (기존 목록 뒤에 붙임)
        private String error = null;
        private String next = null;
        private int count = 0;

        CloadImage(boolean append) {
            this.append = append;
        }

        @Override
        protected void onPreExecute() {
            progressBar.setVisibility(View.VISIBLE);
            progressBar.setProgress(0);
            textView.setText(append ? "다음 페이지 불러오는 중..." : "동기화 중...");
        }

        @Override
        protected List<PostItem> doInBackground(String... urls) {
            List<PostItem> result = new ArrayList<>();

            try {
                JSONObject page = new JSONObject(httpGet(urls[0]));
                count = page.optInt("count", 0);
                next = page.isNull("next") ? null : page.optString("next", null);
                JSONArray results = page.getJSONArray("results");   // 서버가 이미 최신순으로 준다

                for (int i = 0; i < results.length(); i++) {
                    if (isCancelled()) {
                        break;
                    }

                    JSONObject postJson = results.getJSONObject(i);
                    String imageUrl = postJson.optString("image", "");

                    if (imageUrl.isEmpty() || "null".equals(imageUrl)) {
                        continue;
                    }

                    HttpURLConnection imgConn =
                            (HttpURLConnection) new URL(imageUrl).openConnection();
                    imgConn.setConnectTimeout(5000);
                    imgConn.setReadTimeout(5000);
                    Bitmap bitmap;
                    try (InputStream imgStream = imgConn.getInputStream()) {
                        bitmap = BitmapFactory.decodeStream(imgStream);
                    } finally {
                        imgConn.disconnect();
                    }

                    if (bitmap != null) {
                        result.add(new PostItem(
                                postJson.getInt("id"),
                                postJson.optString("author_name", ""),
                                postJson.optString("title", ""),
                                "",     // 본문은 상세 획득 API에서 받는다
                                postJson.optString("published_date", ""),
                                bitmap));
                    }

                    publishProgress((i + 1) * 100 / results.length());
                }

            } catch (IOException | JSONException e) {
                error = e.getMessage();
                e.printStackTrace();
            }

            return result;
        }

        @Override
        protected void onProgressUpdate(Integer... values) {
            progressBar.setProgress(values[0]);
        }

        @Override
        protected void onPostExecute(List<PostItem> images) {
            progressBar.setVisibility(View.GONE);
            swipeRefresh.setRefreshing(false);

            if (error != null) {
                textView.setText("동기화 실패: " + error);
                return;
            }

            if (!append) {
                postList.clear();
                recyclerView.scrollToPosition(0);
            }
            postList.addAll(images);
            adapter.notifyDataSetChanged();
            nextUrl = next;
            totalCount = count;
            updateStatus();
        }
    }

    // 획득 API 호출: 이미지 한 장의 본문, 작성 시각, 이미지 크기, 파일 크기를 받는다
    private class GetDetail extends AsyncTask<String, Void, JSONObject> {

        private final TextView body;
        private final TextView meta;
        private String error = null;

        GetDetail(TextView body, TextView meta) {
            this.body = body;
            this.meta = meta;
        }

        @Override
        protected JSONObject doInBackground(String... urls) {
            try {
                return new JSONObject(httpGet(urls[0]));
            } catch (IOException | JSONException e) {
                error = e.getMessage();
                return null;
            }
        }

        @Override
        protected void onPostExecute(JSONObject json) {
            if (json == null) {
                body.setText("상세 정보를 불러오지 못했습니다: " + error);
                return;
            }
            body.setText(json.optString("text", ""));

            StringBuilder sb = new StringBuilder("#" + json.optInt("id"));
            if (!json.isNull("width") && !json.isNull("height")) {
                sb.append("  ·  ").append(json.optInt("width"))
                        .append("×").append(json.optInt("height"));
            }
            if (!json.isNull("file_size")) {
                sb.append("  ·  ").append(String.format(Locale.ROOT, "%.1f KB",
                        json.optLong("file_size") / 1024.0));
            }
            String created = json.optString("created_date", "");
            if (created.length() >= 16) {
                sb.append("  ·  작성 ").append(created.substring(0, 10))
                        .append(" ").append(created.substring(11, 16));
            }
            meta.setText(sb.toString());
        }
    }

    private class PutPost extends AsyncTask<String, Void, Boolean> {

        private final Uri imageUri;
        private String message = "";

        PutPost(Uri imageUri) {
            this.imageUri = imageUri;
        }

        @Override
        protected void onPreExecute() {
            progressBar.setVisibility(View.VISIBLE);
            progressBar.setIndeterminate(true);
            textView.setText("업로드 중...");
        }

        @Override
        protected Boolean doInBackground(String... params) {
            String title = params[0];
            String text = params[1];
            String author = params[2];
            String boundary = "----PhotoViewer" + System.currentTimeMillis();
            String lineEnd = "\r\n";

            HttpURLConnection conn = null;

            try {
                URL url = new URL(siteUrl + "/api_root/Post/");
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("POST");
                conn.setDoOutput(true);
                conn.setConnectTimeout(10000);
                conn.setReadTimeout(10000);
                conn.setRequestProperty("Authorization", "Token " + token);
                conn.setRequestProperty("Accept", "application/json");
                conn.setRequestProperty("Content-Type",
                        "multipart/form-data; boundary=" + boundary);

                String now = new SimpleDateFormat(
                        "yyyy-MM-dd'T'HH:mm:ssZ", Locale.KOREA).format(new Date());

                DataOutputStream out = new DataOutputStream(conn.getOutputStream());

                writeField(out, boundary, "author_name", author);
                writeField(out, boundary, "title", title);
                writeField(out, boundary, "text", text);
                writeField(out, boundary, "created_date", now);
                writeField(out, boundary, "published_date", now);

                out.writeBytes("--" + boundary + lineEnd);
                out.writeBytes("Content-Disposition: form-data; name=\"image\"; "
                        + "filename=\"upload.jpg\"" + lineEnd);
                out.writeBytes("Content-Type: image/jpeg" + lineEnd);
                out.writeBytes(lineEnd);

                InputStream in = getContentResolver().openInputStream(imageUri);
                byte[] buffer = new byte[8192];
                int read;
                while (in != null && (read = in.read(buffer)) != -1) {
                    out.write(buffer, 0, read);
                }
                if (in != null) {
                    in.close();
                }

                out.writeBytes(lineEnd);
                out.writeBytes("--" + boundary + "--" + lineEnd);
                out.flush();
                out.close();

                int code = conn.getResponseCode();
                if (code == HttpURLConnection.HTTP_CREATED || code == HttpURLConnection.HTTP_OK) {
                    message = "게시 완료";
                    return true;
                }

                message = "게시 실패 (" + code + ") " + readError(conn);
                return false;

            } catch (IOException e) {
                message = "게시 실패: " + e.getMessage();
                e.printStackTrace();
                return false;
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }

        private void writeField(DataOutputStream out, String boundary, String name, String value)
                throws IOException {
            out.writeBytes("--" + boundary + "\r\n");
            out.writeBytes("Content-Disposition: form-data; name=\"" + name + "\"\r\n");
            out.writeBytes("Content-Type: text/plain; charset=UTF-8\r\n");
            out.writeBytes("\r\n");
            out.write(value.getBytes("UTF-8"));
            out.writeBytes("\r\n");
        }

        private String readError(HttpURLConnection conn) {
            try (InputStream es = conn.getErrorStream()) {
                if (es == null) {
                    return "";
                }
                BufferedReader reader = new BufferedReader(new InputStreamReader(es, "UTF-8"));
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
                return sb.toString();
            } catch (IOException e) {
                return "";
            }
        }

        @Override
        protected void onPostExecute(Boolean success) {
            progressBar.setIndeterminate(false);
            progressBar.setVisibility(View.GONE);
            textView.setText(message);
            toast(message);

            if (success) {
                onClickDownload(null);
            }
        }
    }
}
