"""Document workspace fixture on 18056; synthetic PostgreSQL, files and models only.

Create kc_workspace_preview_20261023 in the separate PG18/15440 container first.
Restart preserves edits. Never point pytest at this database.
"""

import os
from pathlib import Path
from uuid import uuid4

import embedding_preview as driver

driver.ROOT = Path(".local/workspace-preview")
driver.DATABASE = "kc_workspace_preview_20261023"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{driver.DATABASE}",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18056",
    KB_DATA_ROOT=str(driver.ROOT),
    KB_SOURCE_ROOT=str(driver.ROOT / "source"),
    KB_BACKUP_ROOT=str(driver.ROOT / "backups"),
    KB_VAULT_MACHINE_KEY_FILE=str(driver.ROOT / "vault-machine.json"),
    KB_WORKER_TOKEN_FILE=str(driver.ROOT / "worker-token"),
    KB_MODEL_URL="http://127.0.0.1:18056/demo",
    KB_SERVICE_URL="http://127.0.0.1:18056",
)


def initialize():
    (driver.ROOT / "source").mkdir(mode=0o700, parents=True, exist_ok=True)
    app = driver.initialize()
    from sqlalchemy import select

    from knowledgecenter import document_trash, knowledge
    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Document, Library, User

    # Reuse the one embedded Qdrant instance instead of opening its directory twice.
    document_trash.qdrant = knowledge.qdrant
    with transaction() as db:
        user = db.scalar(select(User).where(User.username == "embedding-preview"))
        actor = Actor(user.id, "user:" + user.id)
        library = db.scalar(select(Library).where(Library.owner_id == user.id))
        if db.scalar(select(Document.id).where(Document.library_id == library.id).limit(1)):
            return app
        library.name = "产品与设计"
        library.description = "沉淀产品思考、设计决策与团队经验。让每一份文档，成为下一次创作的起点。"
        def write(name, data):
            return invoke(db, actor, name, data, str(uuid4()))
        def page(title, body, parent=None, labels=None, favorite=False, searchable=True):
            doc = write("kb_create_article", {"library_id": library.id, "title": title, "body": body, "parent_id": parent, "search_enabled": searchable})
            return write("kb_update_document", {"document_id": doc["id"], "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"], "labels": labels or [], "favorite": favorite})
        intro = page("产品设计手册", "<h2>让复杂的事情变简单</h2><p>好的设计从理解人的目标开始。这份手册记录我们的工作方式、设计原则与交付标准，帮助每一个想法逐步变成清晰的体验。</p><blockquote><p>让用户专注于想完成的事情，而不必思考工具本身。</p></blockquote><h2>我们相信的三个原则</h2><h3>清晰，先于装饰</h3><p>信息有层次，操作有反馈。把真正重要的内容放在最合适的位置，用克制的视觉语言减少理解成本。</p><h3>一致，但不僵化</h3><p>共用的组件与语义化样式，让不同场景保持熟悉的体验；具体问题仍然值得独立思考。</p><h3>为持续使用而设计</h3><p>从第一次上手到日常工作的每一个细节，都应该值得信赖。</p><h2>从问题到交付</h2><table><tbody><tr><th>阶段</th><th>关注重点</th><th>产出</th></tr><tr><td>理解</td><td>目标、场景和限制</td><td>问题定义</td></tr><tr><td>探索</td><td>路径、结构与反馈</td><td>方案与原型</td></tr><tr><td>验证</td><td>真实任务与边界</td><td>反馈与迭代</td></tr></tbody></table><h2>如何使用这份手册</h2><p>从左侧页面树进入具体主题。你可以收藏常用文档，为页面添加标签，也可以在文档设置中调整上级页面或检索范围。</p>", labels=["设计", "指南"], favorite=True)
        page("01 · 设计语言与组件", "<h2>共同的设计语言</h2><p>颜色、字体、留白与组件，让产品形成一致的表达。</p><h2>控件状态</h2><p>所有输入框保持 1px 边框，通过颜色区分默认、悬停与焦点状态。</p>", parent=intro["id"], labels=["设计", "规范"])
        page("02 · 内容与写作规范", "<h2>把话说清楚</h2><p>先说明结果，再解释原因。使用具体的动词，让每一句话都有价值。</p>", parent=intro["id"], labels=["规范"])
        project = page("知识工作台 · 项目计划", "<h2>项目目标</h2><p>将资料管理、写作和检索连接起来，让知识在日常工作中真正被使用。</p><h2>本期范围</h2><ul><li>清晰的空间与页面层级</li><li>专注的全文阅读与编辑</li><li>可独立控制的检索设置</li></ul><h2>下一步</h2><p>收集实际使用反馈，持续改善内容组织体验。</p>", labels=["项目"], favorite=True)
        page("本周设计评审记录", "<h2>讨论议题</h2><p>页面层次与阅读体验。</p><h2>决定与共识</h2><p>保留简洁的页面结构，把检索放在独立入口。</p><h2>下一步行动</h2><p>验证手机端的导航与编辑。</p>", parent=project["id"], labels=["会议", "项目"])
        page("灵感札记 · 留给自己的空间", "<h2>还没有成形的想法</h2><p>这是一份只用于自己阅读的合成笔记，不参与检索，也不会被 AI 工具读取。</p><h2>今天想记住的事</h2><p>保持好奇，也给想法一点慢慢生长的时间。</p>", labels=["随笔"], searchable=False)
        page("访谈素材 · 待整理", "<h2>访谈记录</h2><p>这里是用于设计验收的合成内容。资料暂时只用于阅读和编辑。</p>", labels=["调研"], searchable=False)
        write("kb_create_library", {"name": "学习与阅读", "description": "记录阅读中的发现与自己的理解。"})
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=18056, access_log=False)
