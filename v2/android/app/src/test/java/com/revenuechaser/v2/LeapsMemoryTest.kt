package com.revenuechaser.v2

import com.revenuechaser.v2.ui.LeapsPlace
import com.revenuechaser.v2.ui.LeapsSession
import com.revenuechaser.v2.ui.Sort
import com.revenuechaser.v2.ui.leapsCards
import com.revenuechaser.v2.ui.leapsListed
import com.revenuechaser.v2.ui.parseLeaps
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.lang.management.ManagementFactory
import java.lang.management.MemoryType
import java.util.concurrent.TimeUnit

/** The contracts of the session that closed the app on 1 Jan 2027: 191 of the 192 MB a phone gave it (#3499). */
private const val CONTRACTS = 47_366
/** Two thirds of that, in MB: the rest is for the other boards and the pictures. */
private const val HEAP = 128

/** What the screen holds at its fullest: the newest day's bytes and list, and an older day read and picked beside it. */
fun main(args: Array<String>) {
    fun cards(d: LeapsSession) = leapsCards(d, leapsListed(d, LeapsPlace(), emptyList()), Sort("vol", true))
    val body = File(args[0]).readBytes()
    val newest = parseLeaps(body).session!!
    val first = cards(newest)
    val older = parseLeaps(File(args[0]).readBytes()).session!!
    val second = cards(older)
    check(first.size == CONTRACTS && second.size == CONTRACTS && first[0].con == second[0].con && body.isNotEmpty())
    val peak = ManagementFactory.getMemoryPoolMXBeans().filter { it.type == MemoryType.HEAP }.sumOf { it.peakUsage.used } shr 20
    println("${body.size shr 20} MB of bytes, at most $peak MB of heap with what was not collected yet")
}

class LeapsMemoryTest {
    @get:Rule val tmp = TemporaryFolder()

    /** In a process of its own: only a small heap shows what an answer needs at once. */
    @Test fun aWholeMarketSessionAndAnOlderOneFitInTwoThirdsOfAPhonesMemory() {
        val file = tmp.newFile("leaps.json")
        file.bufferedWriter().use { out ->
            out.write("""{"ok":true,"session":"2026-12-31","source":"thetadata","source_line":"Source: ThetaData","scope":"","stored":6,"min_sessions":20,"collecting":true,"tested":false,"sessions":[],"prints":[],"print_floors":[],"rows":[""")
            repeat(CONTRACTS) { i ->
                if (i > 0) out.write(",")
                out.write("""{"t":"ZQ${i % 4000}","sym":"ZQ${i % 4000}280121C${"%08d".format(i)}","side":"C","con":"Call ${i % 900} \u00b7 21 Jan 2028","dte":386,"prod":"stocks","prem":null,"vol":${900_000 - i},"oi":${i * 7},"next":null,"chg":null,"st":"pending","share":null,"ask":null,"bid":null,"multi":null,"out":false,"roll":null}""")
            }
            out.write("]}")
        }
        val run = ProcessBuilder(
            File(System.getProperty("java.home"), "bin/java").path, "-Xmx${HEAP}m", "-XX:+UseSerialGC", "-cp", System.getProperty("java.class.path"), "com.revenuechaser.v2.LeapsMemoryTestKt", file.path,
        ).redirectErrorStream(true).redirectOutput(tmp.newFile("said.txt")).start()
        if (!run.waitFor(2, TimeUnit.MINUTES)) run.destroyForcibly()
        val said = File(tmp.root, "said.txt").readText()
        println(said)
        assertEquals(said, 0, run.waitFor())
    }
}
