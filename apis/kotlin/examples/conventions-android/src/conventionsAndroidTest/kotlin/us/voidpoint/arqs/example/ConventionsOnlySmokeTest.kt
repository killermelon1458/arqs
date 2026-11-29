package us.voidpoint.arqs.example

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.Assert.*
import us.voidpoint.arqs.conventions.*
import kotlinx.serialization.json.*
import java.util.Base64
import java.io.ByteArrayOutputStream
import java.util.zip.GZIPOutputStream

@RunWith(AndroidJUnit4::class)
class ConventionsOnlySmokeTest {
    @Test fun offlineConventionsWithoutTransport() {
        try { Class.forName("us.voidpoint.arqs.ARQSClient"); fail("Conventions must not require transport") } catch (_: ClassNotFoundException) { }
        val raw="Android 🌍 雪".toByteArray()
        val compressed=ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(raw) } }.toByteArray()
        val h=buildV1Headers("myapp.android.sample.v1","text/plain",contentTransferEncoding="base64",contentEncoding="gzip",correlationId="9b777b0e6d7a40b19c39885d7bbd76a1")
        val view=decodePacketView(Base64.getEncoder().encodeToString(compressed),h)
        assertTrue(view.errors.isEmpty()); assertEquals("Android 🌍 雪",view.bodyText); assertArrayEquals(raw,view.bodyBytes)
        val utf16=Base64.getEncoder().encodeToString("雪".toByteArray(Charsets.UTF_16LE))
        assertEquals("雪",decodePacketView(utf16,buildV1Headers(TYPE_MESSAGE_V1,"text/plain; charset=utf_16_le",contentTransferEncoding="base64")).bodyText)
        assertEquals(DecodeErrorCode.INVALID_TEXT,decodePacketView(utf16,buildV1Headers(TYPE_MESSAGE_V1,"text/plain; charset=utf-16",contentTransferEncoding="base64")).issues.single().code)
        val receipt=buildReceiptHeaders(TYPE_RECEIPT_RECEIVED_V1,h,"9b777b0e-6d7a-40b1-9c39-885d7bbd76a1")
        assertTrue(shouldIgnoreReceiptRequest(receipt)); assertEquals(getCorrelationId(h),getCorrelationId(receipt))
        assertTrue(buildReactionKey("9b777b0e-6d7a-40b1-9c39-885d7bbd76a1","android","user",emoji="🔥").startsWith("reaction.v1:"))
        val future=buildJsonObject { put("arqs_envelope","v9") }
        assertEquals(DecodeErrorCode.UNSUPPORTED_ENVELOPE,decodePacketView("hidden",future).issues.single().code)
        assertEquals(DecodeErrorCode.SIZE_LIMIT,decodePacketView(Base64.getEncoder().encodeToString(compressed),h,DecodeLimits(1024,2)).issues.single().code)
    }
}
