package us.voidpoint.arqs.conventions

import java.io.ByteArrayOutputStream
import java.util.zip.CRC32
import java.util.zip.Inflater

/** Strict RFC 1952 framing, CRC/size checks, concatenated members and zero padding.
 * Inflater is always released; output size is checked on every bounded chunk.
 */
internal fun boundedGunzip(input: ByteArray, limit: Int): ByteArray {
    val output = ByteArrayOutputStream(minOf(limit, 8192))
    var position = 0
    fun need(count: Int) { require(count >= 0 && position.toLong() + count <= input.size) { "truncated gzip" } }
    fun byte(): Int { need(1); return input[position++].toInt() and 255 }
    fun uint32(): Long { var result = 0L; repeat(4) { shift -> result = result or (byte().toLong() shl (shift * 8)) }; return result }
    while (position < input.size) {
        val start = position
        require(byte() == 0x1f && byte() == 0x8b && byte() == 8) { "invalid gzip header" }
        val flags = byte(); require(flags and 0xe0 == 0)
        need(6); position += 6
        if (flags and 4 != 0) { val length = byte() or (byte() shl 8); need(length); position += length }
        if (flags and 8 != 0) while (byte() != 0) { }
        if (flags and 16 != 0) while (byte() != 0) { }
        if (flags and 2 != 0) {
            val headerCrc = CRC32().apply { update(input, start, position - start) }.value.toInt() and 0xffff
            require(headerCrc == (byte() or (byte() shl 8))) { "invalid gzip header CRC" }
        }
        val inflater = Inflater(true)
        val crc = CRC32(); var memberSize = 0L
        try {
            inflater.setInput(input, position, input.size - position)
            val buffer = ByteArray(8192)
            while (!inflater.finished()) {
                val count = inflater.inflate(buffer)
                if (count == 0 && !inflater.finished()) throw IllegalArgumentException("incomplete gzip deflate stream")
                if (output.size().toLong() + count > limit) failLimit()
                crc.update(buffer, 0, count); output.write(buffer, 0, count); memberSize += count
            }
            position += inflater.totalIn
        } finally { inflater.end() }
        require(uint32() == crc.value) { "invalid gzip CRC" }
        require(uint32() == (memberSize and 0xffffffffL)) { "invalid gzip size" }
        while (position < input.size && input[position] == 0.toByte()) position++
    }
    return output.toByteArray()
}
