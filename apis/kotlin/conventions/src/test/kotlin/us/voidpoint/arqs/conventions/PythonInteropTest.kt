package us.voidpoint.arqs.conventions

import kotlinx.serialization.json.*
import org.junit.jupiter.api.Tag
import org.junit.jupiter.api.Test
import java.io.File
import java.util.concurrent.TimeUnit
import kotlin.test.*

@Tag("python")
class PythonInteropTest {
    private val cases = Json.parseToJsonElement(javaClass.getResource("/fixtures.json")!!.readText()).jsonArray
    private fun peer(payload: JsonObject): JsonElement {
        val output = File.createTempFile("arqs-conventions-peer-", ".json")
        val errors = File.createTempFile("arqs-conventions-peer-", ".err")
        val process = ProcessBuilder(System.getenv("ARQS_PYTHON") ?: "python3", "integration/python_conventions_peer.py")
            .apply { environment()["PYTHONDONTWRITEBYTECODE"] = "1" }
            .redirectOutput(output).redirectError(errors).start()
        try {
            process.outputStream.bufferedWriter(Charsets.UTF_8).use { it.write(payload.toString()) }
            if (!process.waitFor(30,TimeUnit.SECONDS)) { process.destroyForcibly().waitFor(); error("Python conventions peer timed out") }
            check(process.exitValue()==0) { "Python conventions peer failed; exit ${process.exitValue()} (stderr ${errors.length()} bytes)" }
            return Json.parseToJsonElement(output.readText(Charsets.UTF_8))
        } finally { process.destroyForcibly(); output.delete(); errors.delete() }
    }
    private fun JsonObject.string(key: String): String? = this[key]?.jsonPrimitive?.contentOrNull
    private fun JsonObject.objectOrNull(key: String): JsonObject? = this[key] as? JsonObject
    private fun build(args: JsonObject): JsonObject = buildV1Headers(
        args.string("arqs_type")!!, args.string("content_type")!!,
        args.string("content_transfer_encoding") ?: "utf-8", args.string("content_encoding") ?: "identity", args.string("encryption") ?: "none",
        (args["receipt_request"] as? JsonArray)?.toList(), args.string("correlation_id"), args.string("causation_id"), args.objectOrNull("extra_headers"))
    private fun limits(case: JsonObject): DecodeLimits {
        val config=case.objectOrNull("limits") ?: return DecodeLimits()
        return DecodeLimits(config["max_transfer_bytes"]!!.jsonPrimitive.int,config["max_decoded_bytes"]!!.jsonPrimitive.int)
    }
    private fun inspect(case: JsonObject): JsonObject {
        val h=case.objectOrNull("headers"); val view=decodePacketView(case.string("body"),h,limits(case))
        return buildJsonObject {
            fun optional(key:String,value:String?) { put(key,value?.let(::JsonPrimitive) ?: JsonNull) }
            optional("packet_type",getPacketType(h)); optional("correlation_id",getCorrelationId(h)); optional("causation_id",getCausationId(h))
            put("receipt_request",JsonArray(getReceiptRequest(h).map(::JsonPrimitive)))
            put("is_v1",isConventionV1(h)); put("is_receipt",isReceiptType(getPacketType(h)))
            put("is_ping",isPresencePingType(getPacketType(h))); put("is_pong",isPresencePongType(getPacketType(h))); put("ignore_receipts",shouldIgnoreReceiptRequest(h))
            put("view",buildJsonObject {
                put("is_convention_v1",view.isConventionV1); optionalInner("arqs_type",view.arqsType); optionalInner("content_type",view.contentType)
                optionalInner("body_text",view.bodyText); optionalInner("body_bytes",view.bodyBytes?.let(::b64)); put("errors",JsonArray(view.errors.map(::JsonPrimitive)))
            })
            put("rendered",renderPacketText(case.string("body"),case.objectOrNull("data"),h,limits(case)))
        }
    }
    private fun JsonObjectBuilder.optionalInner(name: String,value:String?) { put(name,value?.let(::JsonPrimitive) ?: JsonNull) }
    private fun compareInspection(case: JsonObject, python: JsonObject, kotlin: JsonObject) {
        val label=case.string("name").orEmpty()
        for (key in listOf("packet_type","correlation_id","causation_id","receipt_request","is_v1","is_receipt","is_ping","is_pong","ignore_receipts"))
            assertEquals(python[key],kotlin[key],"$label: $key")
        val difference=case.string("difference")
        if (difference!=null) {
            val view=decodePacketView(case.string("body"),case.objectOrNull("headers"),limits(case))
            assertTrue(view.errors.isNotEmpty(),label)
            if (difference!="ERROR_RENDERING") assertEquals(difference,view.issues.single().code.name,label)
            when (difference) {
                "UNSUPPORTED_CHARSET" -> assertEquals("LookupError",python.string("exception"))
                "ERROR_RENDERING" -> assertNotNull(Json.parseToJsonElement(python.string("rendered")!!) as? JsonObject)
                else -> assertTrue(python["view"]!!.jsonObject["errors"]!!.jsonArray.isEmpty(),label)
            }
            assertTrue(kotlin.string("rendered")!!.startsWith("["),label)
            assertNull(view.bodyText,label)
            return
        }
        assertNull(python["exception"],label)
        val pyView=python["view"]!!.jsonObject; val ktView=kotlin["view"]!!.jsonObject
        for (key in pyView.keys.filter { it!="errors" }) assertEquals(pyView[key],ktView[key],"$label: view.$key")
        val pyErrors=pyView["errors"]!!.jsonArray; val ktErrors=ktView["errors"]!!.jsonArray
        assertEquals(pyErrors.isEmpty(),ktErrors.isEmpty(),"$label: error presence")
        if (pyErrors.isNotEmpty()) {
            assertEquals(pyErrors.first().jsonPrimitive.content.substringBefore(':'),ktErrors.first().jsonPrimitive.content.substringBefore(':'),label)
        } else {
            val pyText=python.string("rendered")!!; val ktText=kotlin.string("rendered")!!
            if (pyText.startsWith("{")) assertEquals(Json.parseToJsonElement(pyText),Json.parseToJsonElement(ktText),label)
            else assertEquals(pyText,ktText,label)
        }
    }
    @Test fun everySharedFixtureComparedDirectlyWithPython() {
        val results=peer(buildJsonObject { put("cases",cases) }).jsonArray
        assertEquals(cases.size,results.size)
        for ((index,element) in cases.withIndex()) {
            val case=element.jsonObject; val result=results[index].jsonObject; val args=case.objectOrNull("args")
            when (case.string("op") ?: "inspect") {
                "inspect" -> compareInspection(case,result,inspect(case))
                "build" -> {
                    if (result["invalid_argument"]==JsonPrimitive(true)) assertFailsWith<IllegalArgumentException> { build(args!!) }
                    else {
                        val headers=build(args!!); assertEquals(result["headers"],headers,case.string("name"))
                        val pyCase=JsonObject(case+ ("headers" to result["headers"]!!))
                        compareInspection(pyCase,result["inspection"]!!.jsonObject,inspect(pyCase))
                    }
                }
                "meta" -> assertEquals(result["meta"],buildClientMeta(args!!.string("client")!!,args.string("adapter"),args.objectOrNull("extra_meta")))
                "receipt" -> assertEquals(result["headers"],buildReceiptHeaders(args!!.string("receipt_arqs_type")!!,args.objectOrNull("original_headers"),args.string("original_packet_id")!!))
                "reaction" -> {
                    val data=case.objectOrNull("data"); val identity=getReactionEmojiIdentity(data)
                    assertEquals(result["identity"],identity?.let { JsonArray(listOf(JsonPrimitive(it.first),JsonPrimitive(it.second))) } ?: JsonNull)
                    assertEquals(result.string("key"),getReactionKey(data)); assertEquals(result.string("rendered"),renderReactionText(data))
                    if (args!=null) assertEquals(result.string("built_key"),buildReactionKey(args.string("for_packet_id")!!,args.string("source_platform")!!,args.string("source_user_id")!!,args.string("emoji"),args.string("emoji_name"),args.string("emoji_id")))
                }
            }
        }
    }
    @Test fun kotlinConstructedHeadersInterpretedByPython() {
        val generated=cases.mapNotNull { element ->
            val c=element.jsonObject
            if(c.string("op")!="build") null else try {
                buildJsonObject { put("name",c["name"]!!); put("headers",build(c["args"]!!.jsonObject)); put("body",c["body"] ?: JsonNull); put("data",c["data"] ?: JsonNull) }
            } catch (_: IllegalArgumentException) { null }
        }
        val results=peer(buildJsonObject { put("cases",JsonArray(generated)) }).jsonArray
        generated.forEachIndexed { index,c -> compareInspection(c,results[index].jsonObject,inspect(c)) }
    }
    @Test fun allExportedConstantsAndPublicInventoryMatchReference() {
        val reference=peer(buildJsonObject { put("op","exports") }).jsonObject
        val constants=buildJsonObject {
            Class.forName("us.voidpoint.arqs.conventions.ConstantsKt").fields.forEach { field -> if(field.type==String::class.java) put(field.name,field.get(null).toString()) }
            put("CORE_V1_HEADERS",JsonArray(CORE_V1_HEADERS.map(::JsonPrimitive)))
        }
        assertEquals(reference["constants"],constants)
        val matrix=File("PARITY.md").readText()
        for (name in reference["names"]!!.jsonArray) assertTrue("`${name.jsonPrimitive.content}`" in matrix,"Missing parity entry: $name")
    }
}
