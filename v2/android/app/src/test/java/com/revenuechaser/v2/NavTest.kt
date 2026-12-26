package com.revenuechaser.v2

import com.revenuechaser.v2.ui.BAR_BOARDS
import com.revenuechaser.v2.ui.BAR_GROUPS
import com.revenuechaser.v2.ui.DESTS
import com.revenuechaser.v2.ui.Dest
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

class NavTest {
    /** A board that is new on the web and not yet on the phone does not fail this; one in another group or place does. */
    @Test fun theBarHasTheWebMenusGroupsAndOrder() {
        val source = File("../../web/src/components/boards.tsx").readText().substringAfter("export const V2_BOARDS").substringBefore("\n];")
        val web = Regex("key: '([^']+)'.*?group: '([^']+)'").findAll(source)
            .map { it.groupValues[2] to if (it.groupValues[1] == "dashboard") "module_welcome" else it.groupValues[1] }.toList()
        val bar = BAR_GROUPS.flatMap { g -> g.boards.map { g.label to it.key } }
        assertEquals(listOf("Home" to "live"), bar - web.toSet())
        assertEquals(web.filter { it in bar }, bar - ("Home" to "live"))
    }

    @Test fun everyBoardIsInOneMainMenu() {
        val all = DESTS.flatMap { (it as? Dest.Group)?.boards ?: listOf((it as Dest.Single).board) }.map { it.key }
        assertEquals(all.sorted(), BAR_BOARDS.map { it.key }.sorted())
    }
}
