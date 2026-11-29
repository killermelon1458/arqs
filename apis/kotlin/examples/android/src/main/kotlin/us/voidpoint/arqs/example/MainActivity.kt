package us.voidpoint.arqs.example

import android.app.Activity
import android.os.Bundle
import android.widget.TextView
import kotlinx.coroutines.*
import us.voidpoint.arqs.*

/** A consumer, not part of the transport core. Supply your deployment URL explicitly. */
class MainActivity : Activity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var client: ARQSClient? = null
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val text = TextView(this).apply { setText(R.string.server_hint) }
        setContentView(text)
        val url = intent.getStringExtra("server") ?: return
        require(url.startsWith("https://"))
        val transport = ARQSClient(url, transportPolicy = TransportPolicy.REQUIRE_HTTPS).also { client = it }
        scope.launch {
            try { text.text = getString(R.string.server_status, transport.health().status) }
            catch (e: CancellationException) { throw e }
            catch (e: ARQSError) { text.text = getString(R.string.connection_failed, e.javaClass.simpleName) }
        }
    }
    override fun onDestroy() { scope.cancel(); client?.close(); super.onDestroy() }
}
