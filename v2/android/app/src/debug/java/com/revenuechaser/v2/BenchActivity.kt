package com.revenuechaser.v2

import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.ReportDrawnWhen
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import com.patrykandpatrick.vico.compose.cartesian.CartesianChartHost
import com.patrykandpatrick.vico.compose.cartesian.data.CartesianChartModelProducer
import com.patrykandpatrick.vico.compose.cartesian.data.candlestickSeries
import com.patrykandpatrick.vico.compose.cartesian.data.lineSeries
import com.patrykandpatrick.vico.compose.cartesian.layer.rememberCandlestickCartesianLayer
import com.patrykandpatrick.vico.compose.cartesian.layer.rememberLineCartesianLayer
import com.patrykandpatrick.vico.compose.cartesian.rememberCartesianChart
import kotlinx.coroutines.delay
import kotlin.random.Random

/**
 * #1768, plan step P8: case 1 draws a 10k-point series (`-e case line`), case 2 replaces the last candle once a
 * second on a 10k-candle chart (`-e case candle`). Frame times are read outside with `dumpsys gfxinfo`.
 * shortcut: a seeded random walk, not real bars: draw cost depends on the point count, not on the values;
 * real bars come with the series route (#1762).
 */
class BenchActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val case = intent.getStringExtra("case") ?: "line"
        val n = intent.getIntExtra("n", 10_000)
        val rnd = Random(1768)
        val close = DoubleArray(n).also { c -> var p = 100.0; for (i in 0 until n) { p *= 1 + rnd.nextDouble(-0.02, 0.02); c[i] = p } }
        val x = (0 until n).map { it.toDouble() }
        setContent {
            val producer = remember { CartesianChartModelProducer() }
            var drawn by remember { mutableStateOf(false) }
            LaunchedEffect(Unit) {
                val t0 = SystemClock.elapsedRealtime()
                if (case == "line") {
                    producer.runTransaction { lineSeries { series(x, close.toList()) } }
                } else {
                    val open = close.mapIndexed { i, c -> if (i == 0) c else close[i - 1] }
                    val hi = close.mapIndexed { i, c -> maxOf(c, open[i]) * 1.005 }
                    val lo = close.mapIndexed { i, c -> minOf(c, open[i]) * 0.995 }
                    producer.runTransaction { candlestickSeries(x, open, close.toList(), lo, hi) }
                    Log.i("RcBench", "first model ${SystemClock.elapsedRealtime() - t0} ms")
                    drawn = true
                    var last = close.last()
                    while (true) {   // case 2: the in-progress bar moves once a second
                        delay(1_000)
                        last *= 1 + rnd.nextDouble(-0.002, 0.002)
                        val t = SystemClock.elapsedRealtime()
                        val c2 = close.toMutableList().also { it[n - 1] = last }
                        val h2 = hi.toMutableList().also { it[n - 1] = maxOf(hi[n - 1], last) }
                        val l2 = lo.toMutableList().also { it[n - 1] = minOf(lo[n - 1], last) }
                        producer.runTransaction { candlestickSeries(x, open, c2, l2, h2) }
                        Log.i("RcBench", "replace ${SystemClock.elapsedRealtime() - t} ms")
                    }
                }
                Log.i("RcBench", "first model ${SystemClock.elapsedRealtime() - t0} ms")
                drawn = true
            }
            ReportDrawnWhen { drawn }
            val layer = if (case == "line") rememberLineCartesianLayer() else rememberCandlestickCartesianLayer()
            CartesianChartHost(rememberCartesianChart(layer), producer, Modifier.fillMaxSize())
            if (!drawn) Text("loading $n")
        }
    }
}
