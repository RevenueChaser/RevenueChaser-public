package com.revenuechaser.v2

import com.revenuechaser.v2.ui.BAR_BOARDS
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

class NavTest {
    /** A board that is new on the web and not yet on the phone does not fail this; one in another place does. */
    @Test fun theBarHasTheWebMenusOrder() {
        val source = File("../../web/src/components/boards.tsx").readText().substringAfter("export const V2_BOARDS").substringBefore("\n];")
        val web = Regex("key: '([^']+)'").findAll(source).map { if (it.groupValues[1] == "dashboard") "module_welcome" else it.groupValues[1] }.toList()
        val bar = BAR_BOARDS.map { it.key }
        assertEquals(bar.toSet().size, bar.size)
        assertEquals(listOf("live"), bar - web.toSet())
        assertEquals(web.filter { it in bar }, bar - "live")
    }
}
