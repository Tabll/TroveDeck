package cn.tabll.knowledgecenter.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import cn.tabll.knowledgecenter.core.*

@Composable
fun SpeechDialog(w: Workspace) {
    val s = w.speech
    val context = LocalContext.current
    var permissionTicket by remember { mutableStateOf("") }
    var fileTicket by remember { mutableStateOf("") }
    val permission =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) s.startRecording(permissionTicket)
            else if (s.current(permissionTicket)) s.message = tr("麦克风权限未授予，仍可选择音频文件。")
        }
    val file =
        rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null) s.select(uri, fileTicket)
        }
    Dialog(
        onDismissRequest = { s.dispose() },
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(
            Modifier.fillMaxWidth().padding(16.dp).heightIn(max = 760.dp),
            shape = MaterialTheme.shapes.large,
        ) {
            Column(
                Modifier.padding(20.dp).imePadding().verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.GraphicEq, null, tint = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(8.dp))
                    Text(
                        tr("语音输入"),
                        fontSize = 21.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = { s.dispose() }) {
                        Icon(Icons.Outlined.Close, tr("关闭语音输入"))
                    }
                }
                Caption(if (s.enabled) s.connection.str("name") else tr("语音服务尚未启用，请联系管理员配置。"))
                Caption(
                    if (s.remaining == null) tr("本周期不限时长 · 单段最多 {0} 秒", s.maximum)
                    else tr("本周期剩余 {0} 秒 · 单段最多 {1} 秒", s.remaining, s.maximum)
                )
                if (s.phase in listOf("loading", "converting", "recognizing", "querying")) {
                    LinearProgressIndicator(Modifier.fillMaxWidth())
                    Caption(
                        mapOf(
                                "loading" to tr("读取服务与额度…"),
                                "converting" to tr("正在本机转换音频…"),
                                "recognizing" to tr("识别中，请稍候…"),
                                "querying" to tr("正在查询原请求…"),
                            )[s.phase]
                            .orEmpty()
                    )
                }
                if (s.phase == "recording") {
                    Text(
                        tr("正在录音  {0} 秒", "%.1f".format(s.elapsed)),
                        fontSize = 22.sp,
                        modifier = Modifier.padding(vertical = 20.dp),
                    )
                    LinearProgressIndicator(
                        progress = { s.elapsed / s.maximum },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Button(onClick = { s.stopRecording() }, modifier = Modifier.fillMaxWidth()) {
                        Icon(Icons.Outlined.Stop, null)
                        Text(tr("停止录音"))
                    }
                } else if (
                    s.phase !in
                        listOf("recognizing", "querying", "unknown", "converting", "loading")
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Button(
                            onClick = {
                                permissionTicket = s.ticket()
                                if (
                                    ContextCompat.checkSelfPermission(
                                        context,
                                        Manifest.permission.RECORD_AUDIO,
                                    ) == PackageManager.PERMISSION_GRANTED
                                )
                                    s.startRecording(permissionTicket)
                                else permission.launch(Manifest.permission.RECORD_AUDIO)
                            },
                            enabled = s.enabled,
                            modifier = Modifier.weight(1f),
                        ) {
                            Icon(Icons.Outlined.Mic, null, Modifier.size(18.dp))
                            Text(tr("开始录音"))
                        }
                        OutlinedButton(
                            onClick = {
                                fileTicket = s.ticket()
                                file.launch(arrayOf("audio/*"))
                            },
                            enabled = s.enabled,
                            modifier = Modifier.weight(1f),
                        ) {
                            Text(tr("选择音频"))
                        }
                    }
                    if (w.synthetic)
                        TextButton(onClick = { s.syntheticClip() }, enabled = s.enabled) {
                            Icon(Icons.Outlined.Science, null, Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text(tr("使用 2 秒合成音频"))
                        }
                }
                s.clip?.let { clip ->
                    if (s.phase != "recording") {
                        Panel {
                            Text(
                                tr("{0} 秒 · 预占 {1} 秒", "%.1f".format(clip.seconds), clip.reserved),
                                fontWeight = FontWeight.Medium,
                            )
                            Caption(tr("已在本机转换为标准 WAV"))
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                TextButton(
                                    onClick = { s.play() },
                                    enabled = s.phase !in listOf("recognizing", "converting"),
                                ) {
                                    Icon(Icons.Outlined.PlayArrow, null)
                                    Text(tr("试听"))
                                }
                                Button(onClick = { s.confirm = true }, enabled = s.canRecognize) {
                                    Text(tr("识别为文字"))
                                }
                            }
                        }
                    }
                }
                s.message?.let { Caption(it) }
                if (s.phase == "unknown")
                    OutlinedButton(onClick = { s.lookup() }, modifier = Modifier.fillMaxWidth()) {
                        Text(tr("查询原请求"))
                    }
                if (s.phase == "result") {
                    OutlinedTextField(
                        s.text,
                        { s.text = it },
                        label = { Text(tr("转写结果 · 可以编辑")) },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 140.dp, max = 300.dp),
                        minLines = 4,
                    )
                    Button(
                        onClick = { s.insert() },
                        enabled = s.text.isNotBlank(),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(tr("插入输入框"))
                    }
                    Caption(tr("插入后仍由你确认发送，不会自动调用助手。"))
                }
                if (s.recent.isNotEmpty()) {
                    SectionLabel(tr("近期本人转写"))
                    s.recent.forEach { value ->
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            TextButton(
                                onClick = { s.lookup(value.id) },
                                modifier = Modifier.weight(1f),
                            ) {
                                Column(horizontalAlignment = Alignment.Start) {
                                    Text(
                                        value.str("text").take(36).ifBlank {
                                            tr(
                                                "{0} · {1} 秒",
                                                value.str("state"),
                                                value.int("charged_seconds"),
                                            )
                                        },
                                        maxLines = 2,
                                    )
                                    Caption(timestamp(value.str("created_at"), w.timezone))
                                }
                            }
                            IconButton(onClick = { s.clearResult(value.id) }) {
                                Icon(Icons.Outlined.DeleteOutline, tr("清除转写文字"))
                            }
                        }
                    }
                    Caption(tr("清除文字不会删除计量记录。原音频不上传到公开存储。"))
                }
            }
        }
    }
    if (s.confirm)
        ConfirmDialog(
            tr("确认发送音频识别？"),
            tr("将向 {0} 发送所选音频，预占 {1} 秒额度。", s.connection.str("name"), s.clip?.reserved ?: 0),
            { s.confirm = false },
            { s.recognize() },
        )
}
