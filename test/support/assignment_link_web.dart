import 'dart:js_interop';

// The Flutter Chrome test harness does not load web/index.html or order_push.js.
@JS('gpmTakeAssignmentOrder')
external set _takeAssignmentOrder(JSFunction handler);

JSString? _noLink() => null;

void installEmptyAssignmentLink() {
  _takeAssignmentOrder = _noLink.toJS;
}
