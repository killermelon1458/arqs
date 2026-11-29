package us.voidpoint.arqs.conventions

import kotlinx.serialization.json.*
import org.junit.jupiter.api.Test
import java.io.ByteArrayOutputStream
import java.nio.charset.StandardCharsets
import java.util.Base64
import java.util.UUID
import java.util.zip.GZIPOutputStream
import kotlin.test.*

internal fun json(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject
internal fun b64(bytes: ByteArray): String = Base64.getEncoder().encodeToString(bytes)
internal fun gzip(bytes: ByteArray): ByteArray = ByteArrayOutputStream().also { output -> GZIPOutputStream(output).use { it.write(bytes) } }.toByteArray()
class ConventionsTest {
    private val uuid = "9b777b0e-6d7a-40b1-9c39-885d7bbd76a1"
    private fun headers(transfer: String = "utf-8", encoding: String = "identity", mime: String = "text/plain; charset=utf-8") =
        buildV1Headers(TYPE_MESSAGE_V1, mime, transfer, encoding)
    private fun error(body: String?, h: JsonObject, expected: DecodeErrorCode, limits: DecodeLimits = DecodeLimits()): DecodedPacketView =
        decodePacketView(body,h,limits).also { assertEquals(expected,it.issues.single().code); assertNull(it.bodyText); assertEquals(1,it.errors.size) }

    @Test fun coreHeadersCustomTypesAndPrecedence() {
        val extras = json("""{"arqs_type":"wrong","content_type":"wrong","x":{"nested":[1,true,null,"雪"]},"correlation_id":"bad","receipt_request":["kept"]}""")
        val h = buildV1Headers("myapp.sensor.sample.v7","application/json",extraHeaders=extras)
        assertEquals("v1",h[HEADER_ARQS_ENVELOPE]!!.jsonPrimitive.content)
        assertEquals("myapp.sensor.sample.v7",getPacketType(h)); assertEquals("application/json",h[HEADER_CONTENT_TYPE]!!.jsonPrimitive.content)
        assertEquals("utf-8",h[HEADER_CONTENT_TRANSFER_ENCODING]!!.jsonPrimitive.content)
        assertEquals("identity",h[HEADER_CONTENT_ENCODING]!!.jsonPrimitive.content); assertEquals("none",h[HEADER_ENCRYPTION]!!.jsonPrimitive.content)
        assertEquals(extras["x"],h["x"]); assertEquals(extras[HEADER_CORRELATION_ID],h[HEADER_CORRELATION_ID])
        assertEquals(listOf("kept"),getReceiptRequest(h)); assertEquals(6,CORE_V1_HEADERS.size)
        val defaults = headers(); assertEquals(CORE_V1_HEADERS.toSet(),defaults.keys)
        val optional = buildV1Headers("custom.v1","text/plain",receiptRequest=listOf(" received ",null,"",true,42,"processed","received"),correlationId=uuid.uppercase(),causationId=uuid.replace("-",""),extraHeaders=extras)
        assertEquals(uuid,getCorrelationId(optional)); assertEquals(uuid,getCausationId(optional))
        assertEquals(listOf("received","True","42","processed","received"),getReceiptRequest(optional))
        assertEquals("wrong",extras["arqs_type"]!!.jsonPrimitive.content)
    }
    @Test fun metadataAndUuidNormalization() {
        assertEquals(json("""{"client":"test"}"""),buildClientMeta("test",adapter=""))
        assertEquals(json("""{"client":null,"adapter":"replacement","extra":[1,null]}"""), buildClientMeta("test","discord",json("""{"client":null,"adapter":"replacement","extra":[1,null]}""")))
        for (value in listOf(uuid,uuid.uppercase(),uuid.replace("-",""),"{$uuid}","urn:uuid:$uuid")) {
            assertEquals(uuid,getCorrelationId(buildV1Headers("custom","application/json",correlationId=value)))
        }
        for (value in listOf("bad","1-1-1-1-1"," $uuid", "")) {
            if (value.isNotEmpty()) assertFailsWith<IllegalArgumentException> { buildV1Headers("x","text/plain",causationId=value) }
            assertNull(getCausationId(buildJsonObject { put(HEADER_CAUSATION_ID,value) }))
        }
    }
    @Test fun inspectionReceiptsAndPresence() {
        assertNull(getPacketType(null)); assertNull(getPacketType(json("""{"arqs_type":null}""")))
        assertEquals("False",getPacketType(json("""{"arqs_type":false}""")))
        assertTrue(isConventionV1(json("""{"arqs_envelope":" V1 "}""")))
        assertFalse(isConventionV1(null)); assertFalse(isConventionV1(json("""{"arqs_envelope":"v2"}""")))
        assertTrue(isReceiptType("receipt.custom.v9")); assertFalse(isReceiptType("Receipt.read.v1")); assertFalse(isReceiptType(null))
        assertTrue(isPresencePingType(TYPE_PRESENCE_PING_V1)); assertFalse(isPresencePingType("ping.v1")); assertFalse(isPresencePingType(null))
        assertTrue(isPresencePongType(TYPE_PRESENCE_PONG_V1)); assertFalse(isPresencePongType(TYPE_PRESENCE_PING_V1))
        assertEquals(emptyList(),getReceiptRequest(json("""{"receipt_request":"received"}""")))
        assertEquals(listOf("received","False","[None]"),getReceiptRequest(json("""{"receipt_request":[null,""," received ",false,[null]]}""")))
        val original=buildV1Headers(TYPE_MESSAGE_V1,"text/plain",receiptRequest=listOf("received"),correlationId=uuid)
        val receipt=buildReceiptHeaders(TYPE_RECEIPT_RECEIVED_V1,original,UUID.fromString(uuid))
        assertTrue(shouldIgnoreReceiptRequest(receipt)); assertFalse(shouldIgnoreReceiptRequest(original)); assertFalse(shouldIgnoreReceiptRequest(null))
        assertEquals(uuid,getCorrelationId(receipt)); assertEquals(uuid,getCausationId(receipt)); assertTrue(getReceiptRequest(receipt).isEmpty())
        assertNull(getCorrelationId(buildReceiptHeaders(TYPE_RECEIPT_READ_V1,null,uuid)))
    }
    @Test fun legacyMissingHeadersAndExplicitUnsupportedEnvelopes() {
        val legacy=decodePacketView("legacy 🌍",null); assertFalse(legacy.isConventionV1); assertEquals("legacy 🌍",legacy.bodyText)
        assertContentEquals("legacy 🌍".toByteArray(),legacy.bodyBytes)
        assertNull(decodePacketView(null,null).bodyBytes); assertEquals("",decodePacketView("",null).bodyText)
        error("text",json("""{"arqs_envelope":"v1"}"""),DecodeErrorCode.MISSING_HEADERS)
        for (key in CORE_V1_HEADERS.filter { it!=HEADER_ARQS_ENVELOPE }) {
            val h=JsonObject(headers().filterKeys { it!=key }); error("text",h,DecodeErrorCode.MISSING_HEADERS)
        }
        val future=JsonObject(headers()+ (HEADER_ARQS_ENVELOPE to JsonPrimitive("v2")))
        error("secret",future,DecodeErrorCode.UNSUPPORTED_ENVELOPE)
        assertFalse(renderPacketText("secret",json("""{"secret":"hidden"}"""),future).contains("hidden"))
        error("ciphertext",json("""{"encryption":"future.cipher"}"""),DecodeErrorCode.UNSUPPORTED_ENCRYPTION)
        error("ciphertext",buildV1Headers("encrypted.v1","text/plain",encryption="age.v1"),DecodeErrorCode.UNSUPPORTED_ENCRYPTION)
    }
    @Test fun utf8Base64AndBinary() {
        val text="Hello 🌍 雪\n"; val bytes=text.toByteArray()
        assertEquals(text,decodePacketView(text,headers()).bodyText)
        val base=decodePacketView(b64(bytes),headers("base64")); assertEquals(text,base.bodyText); assertContentEquals(bytes,base.bodyBytes)
        val binary=byteArrayOf(0,-1,1,-128)
        val decoded=decodePacketView(b64(binary),headers("base64",mime="application/octet-stream"))
        assertNull(decoded.bodyText); assertContentEquals(binary,decoded.bodyBytes); assertTrue(decoded.errors.isEmpty())
        for (body in listOf<String?>(null,"")) {
            assertEquals("",decodePacketView(body,headers()).bodyText)
            assertContentEquals(byteArrayOf(),decodePacketView(body,headers("base64")).bodyBytes)
        }
        error("\uD800",headers(),DecodeErrorCode.INVALID_UTF8)
        for (invalid in listOf("YQ", "YQ=", "YQ===", "YWJj====", "YQ==\n", "YQ==x", "-w==", "雪", "====", "a===", "A")) error(invalid,headers("base64"),DecodeErrorCode.INVALID_BASE64)
        assertEquals("a",decodePacketView("YR==",headers("base64")).bodyText) // Python accepts noncanonical pad bits.
    }
    @Test fun strictTextCharsetsAndMimeInterpretation() {
        for (mime in listOf("TEXT/PLAIN", "application/json", "application/vnd.custom+json; charset='UTF-8'", "application/jsonish"))
            assertEquals("雪",decodePacketView("雪",headers(mime=mime)).bodyText)
        assertNull(decodePacketView("text",headers(mime="application/xml")).bodyText)
        assertEquals("é",decodePacketView("6Q==",headers("base64",mime="text/plain; CHARSET=\"latin-1\"")).bodyText)
        assertEquals("雪",decodePacketView(b64("雪".toByteArray(StandardCharsets.UTF_16)),headers("base64",mime="text/plain; charset=utf-16")).bodyText)
        error("YQA=",headers("base64",mime="text/plain; charset=utf-16"),DecodeErrorCode.INVALID_TEXT)
        val invalid=error("/w==",headers("base64"),DecodeErrorCode.INVALID_TEXT); assertContentEquals(byteArrayOf(-1),invalid.bodyBytes)
        error("aGVsbG8=",headers("base64",mime="text/plain; charset=made-up-charset"),DecodeErrorCode.UNSUPPORTED_CHARSET)
        assertEquals("hello",decodePacketView(b64(byteArrayOf(0xef.toByte(),0xbb.toByte(),0xbf.toByte())+"hello".toByteArray()),headers("base64",mime="text/plain; charset=utf-8-sig")).bodyText)
    }
    @Test fun gzipValidationConcatenationAndLimits() {
        val first=gzip("first 🌍".toByteArray()); val second=gzip("second".toByteArray())
        assertEquals("first 🌍second",decodePacketView(b64(first+second+byteArrayOf(0,0)),headers("base64","gzip")).bodyText)
        assertEquals("",decodePacketView(null,headers("utf-8","gzip")).bodyText)
        for (invalid in listOf("junk".toByteArray(),first.copyOf(first.size-1),first+"junk".toByteArray(),first.copyOf().also { it[it.size-8]=(it[it.size-8].toInt() xor 1).toByte() }))
            error(b64(invalid),headers("base64","gzip"),DecodeErrorCode.INVALID_GZIP)
        val bomb=b64(gzip(ByteArray(100000) { 65 }))
        error(bomb,headers("base64","gzip"),DecodeErrorCode.SIZE_LIMIT,DecodeLimits(1000,1024))
        error("four",headers(),DecodeErrorCode.SIZE_LIMIT,DecodeLimits(3,100))
        error("four",headers(),DecodeErrorCode.SIZE_LIMIT,DecodeLimits(100,3))
        assertTrue(decodePacketView("four",headers(),DecodeLimits(4,4)).errors.isEmpty())
        error(b64(byteArrayOf(1,2,3)),headers("base64"),DecodeErrorCode.SIZE_LIMIT,DecodeLimits(2,100))
        error("legacy",json("{}"),DecodeErrorCode.SIZE_LIMIT,DecodeLimits(3,3))
        assertFailsWith<IllegalArgumentException> { DecodeLimits(-1,0) }
        assertEquals("",decodePacketView("",headers(),DecodeLimits(0,0)).bodyText)
    }
    @Test fun unsupportedCodingsAndErrorRendering() {
        error("abc",headers("rot13"),DecodeErrorCode.UNSUPPORTED_TRANSFER_ENCODING)
        error(null,headers("rot13"),DecodeErrorCode.UNSUPPORTED_TRANSFER_ENCODING)
        error("abc",headers(encoding="zstd"),DecodeErrorCode.UNSUPPORTED_CONTENT_ENCODING)
        val result=renderPacketText("bad",json("""{"should":"not render"}"""),headers("base64"))
        assertTrue(result.startsWith("[message.v1: invalid base64")); assertFalse(result.contains("not render"))
        assertFalse(decodePacketView("sensitive",headers()).toString().contains("sensitive"))
    }
    @Test fun renderingDataCustomSemanticsAndReactions() {
        val arbitrary=json("""{"a":[null,true,9223372036854775807,{"雪":"🌍"}]}""")
        assertEquals("body",renderPacketText("body",arbitrary,headers()))
        assertEquals(arbitrary,Json.parseToJsonElement(renderPacketText(null,arbitrary,buildV1Headers("myapp.sensor.v1","application/json"))))
        assertEquals("[empty message]",renderPacketText(null,null,null))
        assertEquals("reacted with 🔥",renderPacketText(null,json("""{"action":"set","emoji":"🔥"}"""),buildV1Headers(TYPE_REACTION_V1,"application/json")))
        assertEquals("removed reaction :party_blob:",renderReactionText(json("""{"action":" REMOVE ","emoji_name":"party_blob"}""")))
        assertEquals("reacted with custom emoji",renderReactionText(json("""{"action":"set","emoji_name":"custom emoji"}""")))
        assertNull(renderReactionText(json("""{"action":"unknown","emoji":"🔥"}"""))); assertNull(renderReactionText(null))
    }
    @Test fun reactionKeysAndEmojiPriority() {
        val data=json("""{"for_packet_id":"$uuid","source_platform":" Discord ","source_user_id":" 123 ","emoji":"🔥","emoji_name":"fire"}""")
        val key=buildReactionKey(uuid,"discord","123",emoji="🔥")
        assertEquals(key,getReactionKey(data)); assertTrue(key.startsWith("reaction.v1:")); assertEquals(76,key.length)
        assertEquals(key,buildReactionKey(UUID.fromString(uuid),"DISCORD","123",emoji="🔥"))
        assertNotEquals(key,buildReactionKey(uuid,"discord","123",emoji="👍"))
        assertEquals("emoji_id" to "42",getReactionEmojiIdentity(json("""{"emoji_id":" 42 ","emoji":"🔥","emoji_name":"fire"}""")))
        assertEquals("emoji_name" to "name",getReactionEmojiIdentity(json("""{"emoji_name":"::name::"}""")))
        assertNull(getReactionEmojiIdentity(null)); assertNull(getReactionKey(json("{}")))
        assertEquals("manual",getReactionKey(json("""{"reaction_key":" manual "}""")))
        assertFailsWith<IllegalArgumentException> { buildReactionKey(uuid,"","123",emoji="🔥") }
        assertFailsWith<IllegalArgumentException> { buildReactionKey(uuid,"discord","",emoji="🔥") }
        assertFailsWith<IllegalArgumentException> { buildReactionKey(uuid,"discord","123") }
        assertFailsWith<IllegalArgumentException> { buildReactionKey("bad","discord","123",emoji="🔥") }
    }
}
