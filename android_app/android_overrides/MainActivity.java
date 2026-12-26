package com.local.nasheedplayer;

import android.content.Intent;
import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        handleShareIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handleShareIntent(intent);
    }

    private void handleShareIntent(Intent intent) {
        if (intent != null && Intent.ACTION_SEND.equals(intent.getAction()) && "text/plain".equals(intent.getType())) {
            String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
            if (sharedText != null && getBridge() != null && getBridge().getWebView() != null) {
                String escaped = sharedText.replace("\\", "\\\\").replace("'", "\\'");
                getBridge().getWebView().post(() ->
                    getBridge().getWebView().evaluateJavascript("window.handleSharedIntent('" + escaped + "');", null)
                );
            }
        }
    }
}
