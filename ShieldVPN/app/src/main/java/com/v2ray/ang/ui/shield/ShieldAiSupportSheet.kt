package com.v2ray.ang.ui.shield

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.v2ray.ang.shield.ShieldConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

private data class AiChatMsg(val role: String, val text: String)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShieldAiSupportSheet(
    onDismiss: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()
    val messages = remember {
        mutableStateListOf(
            AiChatMsg("bot", "Здравствуйте! Я помощник TASKO VPN. Помогу с подключением, оплатой, ошибками, выбором ключа и настройкой.")
        )
    }
    var input by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var hint by remember { mutableStateOf("Можно задать короткий вопрос. По сложным случаям помогу перейти к @taskovpn_help.") }
    val listState = rememberLazyListState()

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.size - 1)
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = CardBg,
        contentColor = TextPrimary,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp)
                .padding(bottom = 20.dp),
        ) {
            Text(
                text = "TASKO AI Support",
                color = TextPrimary,
                fontSize = 20.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "Помощь по подключению, оплате и ошибкам",
                color = TextMuted,
                fontSize = 13.sp,
                modifier = Modifier.padding(top = 4.dp, bottom = 12.dp),
            )

            LazyColumn(
                state = listState,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(320.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(messages) { msg ->
                    val isUser = msg.role == "user"
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start,
                    ) {
                        Surface(
                            shape = RoundedCornerShape(14.dp),
                            color = if (isUser) Accent.copy(alpha = 0.18f) else Color(0xFF111827),
                            border = androidx.compose.foundation.BorderStroke(
                                1.dp,
                                if (isUser) Accent.copy(alpha = 0.28f) else BorderQuiet,
                            ),
                            modifier = Modifier.fillMaxWidth(0.9f),
                        ) {
                            Text(
                                text = msg.text,
                                color = TextPrimary,
                                fontSize = 14.sp,
                                lineHeight = 20.sp,
                                modifier = Modifier.padding(12.dp),
                            )
                        }
                    }
                }
                if (busy) {
                    item {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            CircularProgressIndicator(modifier = Modifier.size(16.dp), color = Accent, strokeWidth = 2.dp)
                        Text("  Думаю...", color = TextMuted, fontSize = 13.sp)
                        }
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            OutlinedTextField(
                value = input,
                onValueChange = { if (it.length <= 1000) input = it },
                modifier = Modifier.fillMaxWidth(),
                    placeholder = { Text("Например: как подключить iPhone?", color = TextMuted) },
                singleLine = false,
                minLines = 2,
                maxLines = 4,
                colors = OutlinedTextFieldDefaults.colors(
                    focusedTextColor = TextPrimary,
                    unfocusedTextColor = TextPrimary,
                    focusedBorderColor = Accent,
                    unfocusedBorderColor = BorderQuiet,
                    focusedContainerColor = Color.Transparent,
                    unfocusedContainerColor = Color.Transparent,
                    cursorColor = Accent,
                ),
            )
            Spacer(Modifier.height(8.dp))
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = onDismiss) {
                    Text("Отмена", color = TextMuted)
                }
                Spacer(Modifier.weight(1f))
                Button(
                    onClick = {
                        val q = input.trim()
                        if (q.isEmpty() || busy) return@Button
                        input = ""
                        messages.add(AiChatMsg("user", q))
                        busy = true
                                hint = "Думаю над ответом..."
                        scope.launch {
                            val answer = askTaskoAi(q)
                            messages.add(AiChatMsg("bot", answer))
                                    hint = "Можно задать короткий вопрос. По сложным случаям помогу перейти к @taskovpn_help."
                            busy = false
                        }
                    },
                    enabled = !busy,
                    colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = CtaInk),
                ) {
                        Text("Отправить")
                }
            }
            Text(
                text = hint,
                color = TextMuted,
                fontSize = 12.sp,
                modifier = Modifier.padding(top = 6.dp),
            )
        }
    }
}

private suspend fun askTaskoAi(message: String): String = withContext(Dispatchers.IO) {
    val payload = JSONObject()
        .put("message", message)
        .put("context", "android")
        .toString()
    val bases = ShieldConfig.PANEL_API_BASE_URLS.ifEmpty { listOf(ShieldConfig.PANEL_API_BASE_URL) }
    for (base in bases) {
        val endpoint = base.trimEnd('/') + "/api/ai/ask"
        try {
            val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 8000
                readTimeout = 15000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
            }
            conn.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
            val body = stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            conn.disconnect()
            val json = runCatching { JSONObject(body) }.getOrNull()
            val answer = json?.optString("answer")?.trim().orEmpty()
            if (answer.isNotBlank()) return@withContext answer
            val err = json?.optString("error")?.trim().orEmpty()
            if (err.isNotBlank() && code !in 500..599) return@withContext err
        } catch (_: Exception) {
            // try next base
        }
    }
            "Не удалось связаться с помощником. Попробуйте позже или напишите @taskovpn_help."
}
