package studio.autoforge.companion;

import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.os.Build;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "ClipVersion")
public class ClipVersionPlugin extends Plugin {
    @PluginMethod
    public void current(PluginCall call) {
        getActivity().runOnUiThread(() -> {
            if (!getActivity().hasWindowFocus()) {
                call.reject("Clipboard unavailable in background");
                return;
            }
            JSObject result = new JSObject();
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ClipboardManager manager = getContext().getSystemService(ClipboardManager.class);
                ClipDescription clip = manager.getPrimaryClipDescription();
                result.put("version", clip == null ? 0L : clip.getTimestamp());
                result.put("text", clip != null && clip.hasMimeType("text/*"));
                result.put("own", clip != null && "Runfold Sync".equals(clip.getLabel()));
            }
            call.resolve(result);
        });
    }
}
