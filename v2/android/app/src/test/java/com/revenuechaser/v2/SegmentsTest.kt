package com.revenuechaser.v2

import com.revenuechaser.v2.ui.segmentWidths
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** #3512: how the choices of one row share its width. */
class SegmentsTest {
    @Test fun aRowWithoutRoomForAllLabelsLeavesNoneAtZero() {
        assertEquals(listOf(163, 16), segmentWidths(listOf(200, 20), 180))
        assertTrue(segmentWidths(listOf(300, 20, 20), 180).all { it > 0 })
    }

    @Test fun labelsThatFitKeepTheirWidths() {
        assertEquals(listOf(90, 90), segmentWidths(listOf(80, 20), 180))          // equal parts
        assertEquals(listOf(130, 50), segmentWidths(listOf(120, 40), 180))        // its need and half of the 20 left
        assertEquals(emptyList<Int>(), segmentWidths(emptyList(), 180))
        assertEquals(listOf(0, 0), segmentWidths(listOf(0, 0), -4))               // no room at all
    }
}
