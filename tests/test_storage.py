from pathlib import Path

from taskty.models import TaskDraft, TaskUpdate
from taskty.storage import TaskStore


def test_add_list_update_and_done(tmp_path: Path):
    store = TaskStore(tmp_path / "tasks.sqlite3")

    created = store.add_tasks(
        user_id=1,
        drafts=[TaskDraft("написать бота"), TaskDraft("купить кофе", priority=3)],
    )

    assert [task.text for task in created] == ["написать бота", "купить кофе"]
    assert len(store.list_tasks(1)) == 2

    updated = store.apply_updates(
        1,
        [TaskUpdate(id=created[0].id, category="Код", priority=1)],
    )

    assert updated[0].category == "Код"
    assert updated[0].priority == 1

    recategorized = store.update_category(1, created[0].id, "Работа")
    assert recategorized.category == "Работа"
    assert "Работа" in store.list_categories(1)

    store.add_category(1, "Маркетинг")
    assert "Маркетинг" in store.list_categories(1)

    store.rename_category(1, "Работа", "Продажи")
    assert store.get_task(1, created[0].id).category == "Продажи"

    store.delete_category(1, "Продажи")
    assert store.get_task(1, created[0].id).category is None

    empty_category = store.update_category(1, created[0].id, "Без категории")
    assert empty_category.category is None

    reprioritized = store.update_priority(1, created[0].id, 3)
    assert reprioritized.priority == 3

    store.set_edit_state(1, "text", created[0].id, chat_id=100, message_id=200)
    state = store.get_edit_state(1)
    assert state is not None
    assert state.action == "text"
    assert state.task_id == created[0].id
    assert state.chat_id == 100
    assert state.message_id == 200

    store.clear_edit_state(1)
    assert store.get_edit_state(1) is None

    done = store.mark_done(1, created[0].id)

    assert done.status == "done"
    assert len(store.list_tasks(1)) == 1

    store.close()
