package com.mirrordroid.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

public class SyncReceiver extends BroadcastReceiver {
    private static final String PREFS_NAME = "mirrordroid_prefs";
    private static final String KEY_SAVED_LINK = "saved_permanent_link";
    private static final String KEY_SAVED_GLOBAL_LINK = "saved_global_https_link";
    private static final String KEY_SAVED_HOST_KEY = "saved_host_key";
    private static final String KEY_COMPUTER_NAME = "saved_computer_name";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null || intent == null) return;
        SharedPreferences prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        SharedPreferences.Editor ed = prefs.edit();
        boolean changed = false;

        String gUrl = intent.getStringExtra("global_url");
        if (gUrl != null) {
            String cleanG = gUrl.trim().replaceAll("/+$", "");
            if (cleanG.startsWith("https://") && !cleanG.contains("test-publish")) {
                ed.putString(KEY_SAVED_GLOBAL_LINK, cleanG);
                changed = true;
            }
        }

        String hostKey = intent.getStringExtra("host_key");
        if (hostKey != null && hostKey.trim().startsWith("hostkey_")) {
            ed.putString(KEY_SAVED_HOST_KEY, hostKey.trim());
            changed = true;
        }

        String compName = intent.getStringExtra("computer_name");
        if (compName != null && !compName.trim().isEmpty()) {
            ed.putString(KEY_COMPUTER_NAME, compName.trim());
            changed = true;
        }

        String devId = intent.getStringExtra("device_id");
        if (hostKey != null && hostKey.trim().startsWith("hostkey_") && gUrl != null && !gUrl.trim().isEmpty()) {
            String cleanG = gUrl.trim().replaceAll("/+$", "");
            String cleanDev = (devId != null && !devId.trim().isEmpty()) ? devId.trim() : "LAPTOP";
            if (cleanG.startsWith("https://") && !cleanG.contains("test-publish")) {
                ed.putString(KEY_SAVED_LINK, cleanG + "/c/" + cleanDev + "#k=" + hostKey.trim());
                changed = true;
            }
        }

        if (changed) {
            ed.apply();
        }
    }
}
