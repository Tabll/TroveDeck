package cn.tabll.knowledgecenter

import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.fragment.app.FragmentActivity
import cn.tabll.knowledgecenter.core.LanguagePreference
import cn.tabll.knowledgecenter.core.Workspace
import cn.tabll.knowledgecenter.ui.KnowledgeApp

class MainActivity : FragmentActivity() {
    val workspace: Workspace by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        LanguagePreference.restore(applicationContext)
        enableEdgeToEdge()
        setContent { KnowledgeApp(workspace) }
    }

    override fun onStart() {
        super.onStart()
        workspace.onForeground()
        window.decorView.alpha = 1f
    }

    override fun onStop() {
        workspace.onBackground()
        window.decorView.alpha = 0f
        super.onStop()
    }
}
