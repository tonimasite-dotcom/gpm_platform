"""Reuse test doubles from the widget suite only in a disposable runner."""
from pathlib import Path
src = Path("test/support/phone_acceptance.dart.txt").read_text()
parts = []
for name, start, end in [["logist_admin_screen","class AdminTestApi","void main()"],["worker_rating_v2","class RatingUiApi","void main()"],["worker_rating_order_ui","class RatingOrderUiApi","void main()"],["chat_conversation_screen","class FakeApi","void main()"],["crew_attendance","class CrewFakeApi","Widget host("],["worker_orders_screen","class _OrderPushApi","void main()"]]:
    tests = Path("test/" + name + "_test.dart").read_text()
    parts.append(tests[tests.index(start):tests.index(end)])
Path("test/support/phone_acceptance.dart").write_text(src.replace("// FIXTURE_CLASSES", "\n".join(parts)))
