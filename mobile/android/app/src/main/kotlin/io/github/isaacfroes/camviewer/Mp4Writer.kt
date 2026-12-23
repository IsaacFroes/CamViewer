package io.github.isaacfroes.camviewer

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.MediaMuxer
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.File
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Turns a recording from an XMEye camera into an .mp4 that plays anywhere. The input is the
 * app's frame file (lib/rec/recfile.dart, writeFrames): the video as the camera recorded it
 * (H.264 or H.265) with a time for every frame, and the G.711 sound. The video is copied as it
 * is; the sound becomes AAC (MP4 has no place for G.711).
 */
object Mp4Writer {
    private class Frame(val us: Long, val key: Boolean, val data: ByteArray)

    private const val OUT_RATE = 16000
    private val START = byteArrayOf(0, 0, 0, 1)

    fun write(src: File, dst: File) {
        val video = ArrayList<Frame>()
        val audio = ArrayList<Frame>()
        val codec: String
        var width: Int
        var height: Int
        val audioTag: Int
        val audioRate: Int
        DataInputStream(BufferedInputStream(FileInputStream(src), 1 shl 16)).use { inp ->
            val magic = ByteArray(4)
            inp.readFully(magic)
            require(String(magic, Charsets.US_ASCII) == "CVF1") { "not a frame file" }
            val cb = ByteArray(inp.readUnsignedByte())
            inp.readFully(cb)
            codec = String(cb, Charsets.US_ASCII)
            width = inp.readUnsignedShort()
            height = inp.readUnsignedShort()
            audioTag = inp.readUnsignedByte()
            audioRate = inp.readInt()
            while (true) {
                val kind = inp.read()
                if (kind < 0) break
                try {
                    val key = inp.readUnsignedByte() != 0
                    val us = inp.readLong()
                    val data = ByteArray(inp.readInt())
                    inp.readFully(data)
                    (if (kind == 0) video else audio).add(Frame(us, key, data))
                } catch (e: EOFException) {
                    break
                }
            }
        }
        val hevc = codec == "hevc"
        require(hevc || codec == "h264") { "this recording's video can't be put in an .mp4 ($codec)" }
        require(video.isNotEmpty()) { "no video found in this recording" }
        if (width <= 0 || height <= 0) {
            width = 1920
            height = 1080
        }

        // parameter sets (from the key frames) go in the track header; the frames keep the rest
        val params = LinkedHashMap<Int, ByteArray>()
        val wanted = if (hevc) listOf(32, 33, 34) else listOf(7, 8)
        val samples = ArrayList<Frame>(video.size)
        for (f in video) {
            val keep = java.io.ByteArrayOutputStream(f.data.size + 16)
            for (nal in nals(f.data)) {
                val type = nalType(nal, hevc)
                if (type in wanted) {
                    params.putIfAbsent(type, nal)
                    continue
                }
                if (type == (if (hevc) 35 else 9)) continue          // access unit delimiter
                keep.write(START)
                keep.write(nal)
            }
            if (keep.size() > 0) samples.add(Frame(f.us, f.key, keep.toByteArray()))
        }
        require(wanted.all { params.containsKey(it) }) { "this recording has no complete key frame" }
        require(samples.isNotEmpty() && samples[0].key) { "this recording has no complete key frame" }

        val vfmt = MediaFormat.createVideoFormat(if (hevc) "video/hevc" else "video/avc", width, height)
        if (hevc) {
            vfmt.setByteBuffer("csd-0", ByteBuffer.wrap(withStarts(wanted.map { params[it]!! })))
        } else {
            vfmt.setByteBuffer("csd-0", ByteBuffer.wrap(withStarts(listOf(params[7]!!))))
            vfmt.setByteBuffer("csd-1", ByteBuffer.wrap(withStarts(listOf(params[8]!!))))
        }

        val aac = if (audio.isNotEmpty() && audioRate > 0 && (audioTag == 6 || audioTag == 7))
            encodeAac(pcm(audio, audioTag, audioRate)) else null

        val part = File(dst.path + ".part")
        val mux = MediaMuxer(part.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        var started = false
        try {
            val vt = mux.addTrack(vfmt)
            val at = if (aac != null) mux.addTrack(aac.first) else -1
            mux.start()
            started = true
            val info = MediaCodec.BufferInfo()
            var vi = 0
            var ai = 0
            val sound = aac?.second ?: emptyList()
            while (vi < samples.size || ai < sound.size) {
                val videoNext = ai >= sound.size ||
                    (vi < samples.size && samples[vi].us <= sound[ai].second.presentationTimeUs)
                if (videoNext) {
                    val s = samples[vi++]
                    info.set(0, s.data.size, s.us, if (s.key) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0)
                    mux.writeSampleData(vt, ByteBuffer.wrap(s.data), info)
                } else {
                    val (data, inf) = sound[ai++]
                    mux.writeSampleData(at, ByteBuffer.wrap(data), inf)
                }
            }
            mux.stop()
            started = false
        } finally {
            if (started) try { mux.stop() } catch (_: Exception) {}
            mux.release()
        }
        if (!part.renameTo(dst)) {
            part.delete()
            throw IllegalStateException("couldn't write the video file")
        }
    }

    /** NAL units of an Annex B frame, without their start codes. */
    private fun nals(d: ByteArray): List<ByteArray> {
        val out = ArrayList<ByteArray>()
        var i = 0
        var start = -1
        val n = d.size
        while (i + 2 < n) {
            if (d[i].toInt() == 0 && d[i + 1].toInt() == 0 && d[i + 2].toInt() == 1) {
                if (start >= 0) {
                    var end = i
                    while (end > start && d[end - 1].toInt() == 0) end--
                    if (end > start) out.add(d.copyOfRange(start, end))
                }
                i += 3
                start = i
            } else {
                i++
            }
        }
        if (start in 0 until n) out.add(d.copyOfRange(start, n))
        return out
    }

    private fun nalType(nal: ByteArray, hevc: Boolean): Int =
        if (hevc) (nal[0].toInt() shr 1) and 0x3F else nal[0].toInt() and 0x1F

    private fun withStarts(list: List<ByteArray>): ByteArray {
        val out = java.io.ByteArrayOutputStream()
        for (n in list) {
            out.write(START)
            out.write(n)
        }
        return out.toByteArray()
    }

    // ------------------------------------------------------------------ sound
    private fun alaw(v0: Int): Int {
        val v = v0 xor 0x55
        var t = (v and 0x0F) shl 4
        val seg = (v and 0x70) shr 4
        t = when (seg) {
            0 -> t + 8
            1 -> t + 0x108
            else -> (t + 0x108) shl (seg - 1)
        }
        return if (v and 0x80 != 0) t else -t
    }

    private fun ulaw(v0: Int): Int {
        val u = v0.inv() and 0xFF
        var t = ((u and 0x0F) shl 3) + 0x84
        t = t shl ((u and 0x70) shr 4)
        return if (u and 0x80 != 0) 0x84 - t else t - 0x84
    }

    /** The sound as one even 16 kHz track from 0 s: silence where the camera lost some. */
    private fun pcm(frames: List<Frame>, tag: Int, rate: Int): ShortArray {
        var total = 0
        for (f in frames) total = maxOf(total, (f.us * rate / 1_000_000L).toInt() + f.data.size)
        val src = ShortArray(total)
        for (f in frames) {
            val at = (f.us * rate / 1_000_000L).toInt()
            for (j in f.data.indices) {
                val b = f.data[j].toInt() and 0xFF
                src[at + j] = (if (tag == 6) alaw(b) else ulaw(b)).toShort()
            }
        }
        if (rate == OUT_RATE) return src
        val outLen = (total.toLong() * OUT_RATE / rate).toInt()
        val out = ShortArray(outLen)
        for (i in 0 until outLen) {
            val pos = i.toDouble() * rate / OUT_RATE
            val k = pos.toInt()
            val frac = pos - k
            val a = src[minOf(k, total - 1)].toInt()
            val b = src[minOf(k + 1, total - 1)].toInt()
            out[i] = (a + (b - a) * frac).toInt().toShort()
        }
        return out
    }

    private fun encodeAac(pcm: ShortArray): Pair<MediaFormat, List<Pair<ByteArray, MediaCodec.BufferInfo>>>? {
        if (pcm.isEmpty()) return null
        val fmt = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, OUT_RATE, 1).apply {
            setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
            setInteger(MediaFormat.KEY_BIT_RATE, 64000)
            setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16384)
        }
        val raw = ByteBuffer.allocate(pcm.size * 2).order(ByteOrder.LITTLE_ENDIAN)
        raw.asShortBuffer().put(pcm)
        val bytes = raw.array()
        val enc = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
        try {
            enc.configure(fmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            enc.start()
            val out = ArrayList<Pair<ByteArray, MediaCodec.BufferInfo>>()
            var outFmt: MediaFormat? = null
            val info = MediaCodec.BufferInfo()
            var pos = 0
            var inputDone = false
            var lastUs = -1L
            while (true) {
                if (!inputDone) {
                    val ii = enc.dequeueInputBuffer(10_000)
                    if (ii >= 0) {
                        val buf = enc.getInputBuffer(ii)!!
                        buf.clear()
                        val n = minOf(buf.remaining(), bytes.size - pos, 4096) and 1.inv()
                        val us = (pos / 2).toLong() * 1_000_000L / OUT_RATE
                        if (n <= 0) {
                            enc.queueInputBuffer(ii, 0, 0, us, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            inputDone = true
                        } else {
                            buf.put(bytes, pos, n)
                            enc.queueInputBuffer(ii, 0, n, us, 0)
                            pos += n
                        }
                    }
                }
                val oi = enc.dequeueOutputBuffer(info, 10_000)
                if (oi == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    outFmt = enc.outputFormat
                } else if (oi >= 0) {
                    val buf = enc.getOutputBuffer(oi)!!
                    if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0 && info.size > 0 &&
                        info.presentationTimeUs > lastUs) {
                        val data = ByteArray(info.size)
                        buf.position(info.offset)
                        buf.get(data)
                        val copy = MediaCodec.BufferInfo()
                        copy.set(0, info.size, info.presentationTimeUs, 0)
                        out.add(data to copy)
                        lastUs = info.presentationTimeUs
                    }
                    enc.releaseOutputBuffer(oi, false)
                    if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
                }
            }
            return Pair(outFmt ?: enc.outputFormat, out)
        } finally {
            try { enc.stop() } catch (_: Exception) {}
            enc.release()
        }
    }
}
