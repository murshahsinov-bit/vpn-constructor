package com.v2ray.ang.ui.shield

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.v2ray.ang.shield.ShieldAppAuthApi
import com.v2ray.ang.shield.ShieldPrefs
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun ShieldAccountScreen(
    email: String?,
    userId: String?,
    plan: String?,
    expiresAt: Long,
    active: Boolean,
    onBack: () -> Unit,
    onOpenPremium: () -> Unit,
    onLogout: () -> Unit,
    onSupport: () -> Unit,
) {
    val ctx = LocalContext.current
    val planLabel = when {
        !active -> "Не активен"
        (plan ?: "").lowercase().let { it.contains("trial") || it == "free" } -> "Бесплатный / Триал"
        else -> "Премиум"
    }
    val expText = if (expiresAt > 0L) SimpleDateFormat("dd.MM.yyyy", Locale.getDefault()).format(Date(expiresAt * 1000L)) else "—"

    Column(
        modifier = Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(ScreenTop, ScreenBottom))).padding(16.dp).verticalScroll(rememberScrollState())
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("← Назад", color = TextMuted) }
        }
        Spacer(Modifier.height(8.dp))
        Box(
            modifier = Modifier.fillMaxWidth().background(
                Brush.linearGradient(listOf(AccentBlue.copy(alpha = 0.45f), Accent.copy(alpha = 0.25f), CardBg)),
                RoundedCornerShape(24.dp)
            ).border(1.dp, CardBorder, RoundedCornerShape(24.dp)).padding(20.dp)
        ) {
            Column {
                Box(Modifier.size(56.dp).clip(CircleShape).background(Color.White.copy(alpha = 0.12f)), contentAlignment = Alignment.Center) {
                    Text((email?.firstOrNull()?.uppercaseChar()?.toString() ?: "T"), color = TextPrimary, fontWeight = FontWeight.SemiBold, fontSize = 22.sp)
                }
                Spacer(Modifier.height(12.dp))
                Text(email ?: "Гость", color = TextPrimary, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("ID: ${userId ?: "—"}", color = TextMuted, fontSize = 13.sp)
                    if (!userId.isNullOrBlank()) {
                        Spacer(Modifier.width(8.dp))
                        Text("Копировать", color = Accent, fontSize = 12.sp, modifier = Modifier.clickable {
                            val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            cm.setPrimaryClip(ClipData.newPlainText("user_id", userId))
                        })
                    }
                }
            }
        }

        Spacer(Modifier.height(16.dp))
        InfoCard("Текущий план", planLabel)
        Spacer(Modifier.height(10.dp))
        InfoCard("Срок действия", expText)
        Spacer(Modifier.height(18.dp))

        Button(
            onClick = onOpenPremium,
            modifier = Modifier.fillMaxWidth().height(52.dp),
            shape = RoundedCornerShape(14.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = CtaInk)
        ) { Text("Пополнение / Продлить", fontWeight = FontWeight.SemiBold) }

        Spacer(Modifier.height(10.dp))
        OutlinedButton(
            onClick = onSupport,
            modifier = Modifier.fillMaxWidth().height(50.dp),
            shape = RoundedCornerShape(14.dp),
        ) { Text("Поддержка @shakhsinovvv", color = TextPrimary) }

        Spacer(Modifier.height(10.dp))
        TextButton(onClick = onLogout, modifier = Modifier.align(Alignment.CenterHorizontally)) { Text("Выйти", color = Danger) }
    }
}

@Composable
private fun InfoCard(title: String, value: String) {
    Column(modifier = Modifier.fillMaxWidth().background(CardBg, RoundedCornerShape(16.dp)).border(1.dp, CardBorder, RoundedCornerShape(16.dp)).padding(16.dp)) {
        Text(title, color = TextMuted, fontSize = 13.sp)
        Spacer(Modifier.height(6.dp))
        Text(value, color = TextPrimary, fontSize = 16.sp, fontWeight = FontWeight.Medium)
    }
}

private data class PlanUi(val id: String, val title: String, val price: String, val badge: String? = null)

@Composable
fun ShieldPremiumScreen(
    appUserId: String?,
    onBack: () -> Unit,
    onPaymentSuccess: () -> Unit,
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val plans = listOf(
        PlanUi("m1", "1 месяц", "59 ₽"),
        PlanUi("m3", "3 месяца", "149 ₽"),
        PlanUi("m6", "6 месяцев", "249 ₽", "Популярно"),
        PlanUi("y1", "12 месяцев", "399 ₽"),
    )
    var selectedPlan by remember { mutableStateOf("m6") }
    var method by remember { mutableStateOf("sbp") } // sbp | card | crypto
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    var waitingPayment by remember { mutableStateOf(false) }

    LaunchedEffect(waitingPayment) {
        if (!waitingPayment) return@LaunchedEffect
        val token = ShieldPrefs.appSessionToken() ?: return@LaunchedEffect
        repeat(120) { // ~6 min
            val res = withContext(Dispatchers.IO) { ShieldAppAuthApi.me(token) }
            if (res.ok && res.data != null) {
                val p = res.data
                ShieldPrefs.setAppPlan(p.planCode.ifBlank { p.plan })
                ShieldPrefs.setAppExpiresAt(p.expiresAt)
                if (p.feedUrl.isNotBlank()) ShieldPrefs.setAppFeedUrl(p.feedUrl)
                if (p.active && !p.planCode.equals("trial", true) && !p.planCode.equals("free", true)) {
                    waitingPayment = false
                    msg = "Оплата подтверждена. Подписка активна."
                    onPaymentSuccess()
                    return@LaunchedEffect
                }
            }
            delay(3000)
        }
        waitingPayment = false
        if (msg == null) msg = "Платёж ещё не подтверждён. Если оплатили — обновите статус в профиле."
    }

    Column(modifier = Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(ScreenTop, ScreenBottom))).padding(16.dp).verticalScroll(rememberScrollState())) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("← Назад", color = TextMuted) }
        }
        Text("Премиум", color = TextPrimary, fontSize = 28.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(6.dp))
        Text("Быстрый и стабильный доступ без ограничений", color = TextMuted, fontSize = 14.sp)
        Spacer(Modifier.height(16.dp))

        // Comparison
        Column(modifier = Modifier.fillMaxWidth().background(CardBg, RoundedCornerShape(18.dp)).border(1.dp, CardBorder, RoundedCornerShape(18.dp)).padding(14.dp)) {
            CompareRow("Параметр", "Бесплатный", "Премиум", header = true)
            CompareRow("Скорость", "Обычная", "Максимальная")
            CompareRow("Серверы", "Базовые", "Все")
            CompareRow("Локации", "Ограничено", "Все страны")
            CompareRow("Без рекламы", "—", "Да")
            CompareRow("Стабильность 4G", "—", "Да")
            CompareRow("Поддержка 24/7", "—", "Да")
        }

        Spacer(Modifier.height(16.dp))
        plans.forEach { p ->
            val selected = selectedPlan == p.id
            Box(
                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)
                    .background(if (selected) AccentBlue.copy(alpha = 0.18f) else CardBg, RoundedCornerShape(16.dp))
                    .border(1.dp, if (selected) Accent else CardBorder, RoundedCornerShape(16.dp))
                    .clickable { selectedPlan = p.id }
                    .padding(14.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(p.title, color = TextPrimary, fontWeight = FontWeight.Medium)
                        if (p.badge != null) Text(p.badge, color = Accent, fontSize = 12.sp)
                    }
                    Text(p.price, color = TextPrimary, fontWeight = FontWeight.SemiBold)
                }
            }
        }

        Spacer(Modifier.height(14.dp))
        Text("Способ оплаты", color = TextPrimary, fontWeight = FontWeight.Medium)
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            MethodChip("СБП", method == "sbp") { method = "sbp" }
            MethodChip("Карта РФ", method == "card") { method = "card" }
            MethodChip("Крипто", method == "crypto") { method = "crypto" }
        }

        if (!msg.isNullOrBlank()) {
            Spacer(Modifier.height(10.dp))
            Text(msg!!, color = if (msg!!.contains("подтверждена", true)) Accent else Warning, fontSize = 13.sp)
        }

        Spacer(Modifier.height(16.dp))
        Button(
            onClick = {
                scope.launch {
                    val token = ShieldPrefs.appSessionToken()
                    val uid = appUserId ?: ShieldPrefs.appUserId()
                    if (token.isNullOrBlank() || uid.isNullOrBlank()) {
                        msg = "Сначала войдите в аккаунт."
                        return@launch
                    }
                    busy = true; msg = null
                    val res = withContext(Dispatchers.IO) { ShieldAppAuthApi.createPayment(token, uid, selectedPlan, method) }
                    busy = false
                    val url = res.data?.optString("payment_url").orEmpty()
                    if (res.ok && url.isNotBlank()) {
                        runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
                        waitingPayment = true
                        msg = "Ожидаем подтверждение оплаты..."
                    } else {
                        msg = res.error ?: res.data?.optString("detail") ?: "Не удалось создать платёж"
                    }
                }
            },
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(54.dp),
            shape = RoundedCornerShape(16.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color.Transparent, contentColor = Color.White),
            contentPadding = PaddingValues()
        ) {
            Box(
                modifier = Modifier.fillMaxSize().background(Brush.horizontalGradient(listOf(Accent, AccentBlue)), RoundedCornerShape(16.dp)),
                contentAlignment = Alignment.Center
            ) {
                if (busy || waitingPayment) CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = Color.White)
                else Text("Продолжить", fontWeight = FontWeight.SemiBold, color = Color.White)
            }
        }
        Spacer(Modifier.height(20.dp))
    }
}

@Composable
private fun CompareRow(a: String, b: String, c: String, header: Boolean = false) {
    Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        val w = if (header) FontWeight.SemiBold else FontWeight.Normal
        val color = if (header) TextMuted else TextPrimary
        Text(a, modifier = Modifier.weight(1.1f), color = color, fontSize = 12.sp, fontWeight = w)
        Text(b, modifier = Modifier.weight(0.9f), color = if (header) TextMuted else TextMuted, fontSize = 12.sp, textAlign = TextAlign.Center, fontWeight = w)
        Text(c, modifier = Modifier.weight(0.9f), color = if (header) Accent else TextPrimary, fontSize = 12.sp, textAlign = TextAlign.Center, fontWeight = w)
    }
}

@Composable
private fun MethodChip(label: String, selected: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier.background(if (selected) Accent.copy(alpha = 0.18f) else CardBg, RoundedCornerShape(12.dp))
            .border(1.dp, if (selected) Accent else CardBorder, RoundedCornerShape(12.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 10.dp)
    ) {
        Text(label, color = if (selected) Accent else TextPrimary, fontSize = 13.sp)
    }
}
