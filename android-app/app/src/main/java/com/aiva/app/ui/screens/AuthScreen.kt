package com.aiva.app.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.aiva.app.BuildConfig
import com.aiva.app.data.repository.AppAuthState
import com.aiva.app.ui.components.AivaLogoMark
import com.aiva.app.ui.components.VoiceUiState
import com.aiva.app.ui.theme.LocalAivaColors

@Composable
fun SplashScreen() {
    val colors = LocalAivaColors.current
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
            AivaLogoMark(voiceState = VoiceUiState.THINKING, size = 72.dp)
            Text(
                text = "AIVA",
                style = MaterialTheme.typography.displayLarge,
                color = colors.textPrimary
            )
            CircularProgressIndicator(color = colors.accentBrown)
        }
    }
}

@Composable
fun AuthScreen(
    authState: AppAuthState,
    gateState: String,
    pendingDeviceId: String,
    otpSent: Boolean,
    otpBusy: Boolean,
    banner: String,
    initialServerUrl: String,
    onServerUrlSave: (String) -> Unit,
    onRequestOtp: (email: String, name: String, isRegister: Boolean) -> Unit,
    onVerifyOtp: (email: String, otp: String, name: String) -> Unit,
    onResetOtp: () -> Unit,
    onRefreshStatus: () -> Unit,
    onRequestDeviceApprovalOtp: (String) -> Unit,
    onApproveDeviceOtp: (String, String) -> Unit,
    onLogout: () -> Unit
) {
    val colors = LocalAivaColors.current
    var isRegister by remember { mutableStateOf(false) }
    var email by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var otp by remember { mutableStateOf("") }
    var approvalOtp by remember { mutableStateOf("") }
    var showAdvanced by remember { mutableStateOf(false) }
    var serverUrl by remember { mutableStateOf(initialServerUrl) }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        contentAlignment = Alignment.Center
    ) {
        Card(
            modifier = Modifier.widthIn(max = 460.dp).fillMaxWidth(),
            shape = RoundedCornerShape(24.dp),
            colors = CardDefaults.cardColors(containerColor = colors.bgCard),
            border = BorderStroke(1.dp, colors.borderCard)
        ) {
            Column(
                modifier = Modifier.padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(14.dp)
            ) {
                AivaLogoMark(size = 56.dp)
                Text("AIVA", style = MaterialTheme.typography.displayLarge, color = colors.textPrimary)
                Text(
                    text = "Your Personal AI Work Assistant",
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.textSecondary,
                    textAlign = TextAlign.Center
                )

                if (banner.isNotBlank()) {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = colors.bgSubtle),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(
                            text = banner,
                            style = MaterialTheme.typography.bodyMedium,
                            color = colors.textPrimary,
                            modifier = Modifier.padding(12.dp)
                        )
                    }
                }

                when (authState) {
                    AppAuthState.VERIFICATION_PENDING -> {
                        Text(
                            text = "Account Verification Required ($gateState)",
                            style = MaterialTheme.typography.titleMedium,
                            color = colors.textPrimary,
                            textAlign = TextAlign.Center
                        )
                        Text(
                            text = "Complete WhatsApp or owner approval on your account, then tap Check Status.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = colors.textSecondary,
                            textAlign = TextAlign.Center
                        )
                        Button(
                            onClick = onRefreshStatus,
                            enabled = !otpBusy,
                            modifier = Modifier.fillMaxWidth().height(50.dp),
                            shape = RoundedCornerShape(25.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                        ) {
                            Text("Check Verification Status")
                        }
                        TextButton(onClick = onLogout) {
                            Text("Sign out", color = colors.textMuted)
                        }
                    }

                    AppAuthState.DEVICE_APPROVAL_PENDING -> {
                        Text(
                            text = "Approve This Phone",
                            style = MaterialTheme.typography.titleMedium,
                            color = colors.textPrimary
                        )
                        Text(
                            text = "You already have a trusted device on this account. Approve this phone from your Windows AIVA app, or request an email OTP below.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = colors.textSecondary,
                            textAlign = TextAlign.Center
                        )
                        Button(
                            onClick = onRefreshStatus,
                            enabled = !otpBusy,
                            modifier = Modifier.fillMaxWidth().height(48.dp),
                            shape = RoundedCornerShape(24.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                        ) {
                            Text("I Approved on PC — Continue")
                        }
                        OutlinedButton(
                            onClick = { onRequestDeviceApprovalOtp(pendingDeviceId) },
                            enabled = !otpBusy,
                            modifier = Modifier.fillMaxWidth().height(46.dp),
                            shape = RoundedCornerShape(23.dp)
                        ) {
                            Text("Send Approval OTP to Email")
                        }
                        OutlinedTextField(
                            value = approvalOtp,
                            onValueChange = { if (it.length <= 6) approvalOtp = it },
                            label = { Text("6-digit Approval OTP") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Button(
                            onClick = { onApproveDeviceOtp(pendingDeviceId, approvalOtp) },
                            enabled = !otpBusy && approvalOtp.length == 6,
                            modifier = Modifier.fillMaxWidth().height(48.dp),
                            shape = RoundedCornerShape(24.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = colors.sunCoral, contentColor = colors.accentText)
                        ) {
                            Text("Approve with Email OTP")
                        }
                        TextButton(onClick = onLogout) {
                            Text("Cancel & Sign Out", color = colors.textMuted)
                        }
                    }

                    else -> {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                onClick = { isRegister = false; onResetOtp() },
                                shape = RoundedCornerShape(20.dp),
                                border = BorderStroke(1.dp, if (!isRegister) colors.accentBrown else colors.borderCard)
                            ) {
                                Text("Sign In", fontWeight = if (!isRegister) FontWeight.Bold else FontWeight.Normal)
                            }
                            OutlinedButton(
                                onClick = { isRegister = true; onResetOtp() },
                                shape = RoundedCornerShape(20.dp),
                                border = BorderStroke(1.dp, if (isRegister) colors.accentBrown else colors.borderCard)
                            ) {
                                Text("Register", fontWeight = if (isRegister) FontWeight.Bold else FontWeight.Normal)
                            }
                        }

                        if (isRegister && !otpSent) {
                            OutlinedTextField(
                                value = name,
                                onValueChange = { name = it },
                                label = { Text("Your Name") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                        }

                        OutlinedTextField(
                            value = email,
                            onValueChange = { email = it },
                            label = { Text("Email Address") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                            enabled = !otpSent,
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )

                        if (otpSent) {
                            OutlinedTextField(
                                value = otp,
                                onValueChange = { if (it.length <= 6) otp = it },
                                label = { Text("6-digit Verification Code") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth()
                            )
                            Button(
                                onClick = { onVerifyOtp(email, otp, name) },
                                enabled = !otpBusy && otp.trim().length == 6,
                                modifier = Modifier.fillMaxWidth().height(50.dp),
                                shape = RoundedCornerShape(25.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                            ) {
                                if (otpBusy) CircularProgressIndicator(color = colors.accentText, modifier = Modifier.height(20.dp))
                                else Text("Verify & Connect")
                            }
                            TextButton(onClick = onResetOtp) {
                                Text("Use another email / Resend", color = colors.textMuted)
                            }
                        } else {
                            Button(
                                onClick = { onRequestOtp(email, name, isRegister) },
                                enabled = !otpBusy && email.isNotBlank(),
                                modifier = Modifier.fillMaxWidth().height(50.dp),
                                shape = RoundedCornerShape(25.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = colors.accentBrown, contentColor = colors.accentText)
                            ) {
                                if (otpBusy) CircularProgressIndicator(color = colors.accentText, modifier = Modifier.height(20.dp))
                                else Text("Send Email OTP")
                            }
                        }

                        if (BuildConfig.DEBUG) {
                            TextButton(onClick = { showAdvanced = !showAdvanced }) {
                                Text(if (showAdvanced) "Hide Server URL" else "Server Endpoint", color = colors.textMuted)
                            }
                            if (showAdvanced) {
                                OutlinedTextField(
                                    value = serverUrl,
                                    onValueChange = { serverUrl = it },
                                    label = { Text("Server URL (dev)") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                OutlinedButton(
                                    onClick = { onServerUrlSave(serverUrl) },
                                    shape = RoundedCornerShape(20.dp),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text("Apply Server URL")
                                }
                            }
                        }
                    }
                }
                Spacer(modifier = Modifier.height(4.dp))
            }
        }
    }
}
