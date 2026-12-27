package com.v2ray.ang.ui.shield

import android.app.Activity
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.credentials.CredentialManager
import androidx.credentials.GetCredentialRequest
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.shield.ShieldAppAuthApi
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun ShieldAuthScreen(
    busy: Boolean,
    message: String?,
    onClose: () -> Unit,
    onAuthed: (ShieldAppAuthApi.AppProfile) -> Unit,
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var email by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var step by remember { mutableStateOf("email") } // email | code
    var localBusy by remember { mutableStateOf(false) }
    var localMsg by remember { mutableStateOf<String?>(null) }

    val isBusy = busy || localBusy
    val showMsg = localMsg ?: message

    fun setMsg(m: String?) { localMsg = m }

    suspend fun runGoogle() {
        val clientId = BuildConfig.GOOGLE_WEB_CLIENT_ID.trim()
        if (clientId.isBlank()) {
            setMsg("Google вход не настроен. Используйте вход по email.")
            return
        }
        localBusy = true
        setMsg(null)
        try {
            val act = ctx as? Activity ?: throw IllegalStateException("Нет активного экрана")
            val option = GetGoogleIdOption.Builder()
                .setFilterByAuthorizedAccounts(false)
                .setServerClientId(clientId)
                .build()
            val req = GetCredentialRequest.Builder().addCredentialOption(option).build()
            val cm = CredentialManager.create(act)
            val result = cm.getCredential(act, req)
            val cred = result.credential
            val googleCred = GoogleIdTokenCredential.createFrom(cred.data)
            val idToken = googleCred.idToken
            val res = withContext(Dispatchers.IO) { ShieldAppAuthApi.googleSignIn(idToken) }
            if (res.ok && res.data != null) {
                onAuthed(res.data)
            } else {
                setMsg(mapAuthError(res.error))
            }
        } catch (t: Throwable) {
            setMsg(t.message ?: "Не удалось выполнить вход через Google")
        } finally {
            localBusy = false
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(ScreenTop, ScreenBottom)))
            .padding(20.dp)
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().align(Alignment.Center),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text("TASKO VPN", color = TextPrimary, fontSize = 28.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            Text("Войдите, чтобы активировать доступ", color = TextMuted, fontSize = 14.sp, textAlign = TextAlign.Center)
            Spacer(Modifier.height(24.dp))

            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(CardBg, RoundedCornerShape(20.dp))
                    .border(1.dp, CardBorder, RoundedCornerShape(20.dp))
                    .padding(16.dp)
            ) {
                Button(
                    onClick = { scope.launch { runGoogle() } },
                    enabled = !isBusy,
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFF4F6FB), contentColor = Color(0xFF111827))
                ) {
                    Text("Продолжить с Google", fontWeight = FontWeight.Medium)
                }

                Spacer(Modifier.height(16.dp))
                Text("или по email", color = TextMuted, fontSize = 13.sp, modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center)
                Spacer(Modifier.height(12.dp))

                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it; if (step == "code") step = "email" },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    enabled = !isBusy,
                    label = { Text("Email") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                    colors = authFieldColors()
                )

                if (step == "code") {
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = code,
                        onValueChange = { code = it.filter { c -> c.isDigit() }.take(6) },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        enabled = !isBusy,
                        label = { Text("Код из письма") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        colors = authFieldColors()
                    )
                }

                Spacer(Modifier.height(14.dp))

                Button(
                    onClick = {
                        scope.launch {
                            localBusy = true
                            setMsg(null)
                            try {
                                if (step == "email") {
                                    val res = withContext(Dispatchers.IO) { ShieldAppAuthApi.sendEmailCode(email) }
                                    if (res.ok) {
                                        step = "code"
                                        setMsg("Код отправлен на $email")
                                    } else setMsg(mapAuthError(res.error))
                                } else {
                                    val res = withContext(Dispatchers.IO) { ShieldAppAuthApi.verifyEmailCode(email, code) }
                                    if (res.ok && res.data != null) onAuthed(res.data) else setMsg(mapAuthError(res.error))
                                }
                            } catch (t: Throwable) {
                                setMsg(t.message ?: "Ошибка сети")
                            } finally { localBusy = false }
                        }
                    },
                    enabled = !isBusy && email.contains("@") && (step == "email" || code.length == 6),
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = CtaInk)
                ) {
                    if (isBusy) CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = CtaInk)
                    else Text(if (step == "email") "Получить код" else "Войти", fontWeight = FontWeight.SemiBold)
                }

                if (step == "code") {
                    TextButton(onClick = { if (!isBusy) { step = "email"; code = "" } }, modifier = Modifier.align(Alignment.End)) {
                        Text("Изменить email", color = TextMuted)
                    }
                }

                if (!showMsg.isNullOrBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text(showMsg, color = if (showMsg.contains("отправлен", true)) Accent else Warning, fontSize = 13.sp)
                }
            }

            Spacer(Modifier.height(16.dp))
            TextButton(onClick = onClose, enabled = !isBusy) { Text("Продолжить без входа", color = TextMuted) }
        }
    }
}

@Composable
private fun authFieldColors() = OutlinedTextFieldDefaults.colors(
    focusedTextColor = TextPrimary,
    unfocusedTextColor = TextPrimary,
    focusedBorderColor = Accent.copy(alpha = 0.7f),
    unfocusedBorderColor = CardBorder,
    focusedContainerColor = ScreenTop,
    unfocusedContainerColor = ScreenTop,
    focusedLabelColor = TextMuted,
    unfocusedLabelColor = TextMuted,
    cursorColor = Accent,
)

private fun mapAuthError(err: String?): String = when (err) {
    "rate_limited" -> "Слишком часто. Подождите минуту и попробуйте снова."
    "invalid_code" -> "Неверный код. Проверьте письмо."
    "invalid_code_format" -> "Введите 6-значный код."
    "code_expired" -> "Код истёк. Запросите новый."
    "code_not_found" -> "Сначала запросите код на email."
    "too_many_attempts" -> "Слишком много попыток. Запросите новый код."
    "mail_provider_not_configured" -> "Отправка email временно не настроена. Попробуйте позже."
    "google_token_audience_mismatch" -> "Google аккаунт не подходит для этого приложения."
    "invalid_google_token" -> "Не удалось подтвердить Google аккаунт."
    "app_unauthorized" -> "Сессия истекла. Войдите снова."
    else -> err?.takeIf { it.isNotBlank() } ?: "Ошибка. Попробуйте ещё раз."
}
