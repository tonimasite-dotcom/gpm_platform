import 'dart:js_interop';

@JS('gpmPrepareOrderPush')
external JSPromise<JSString> _prepareOrderPush(JSString key);

@JS('gpmEnableOrderPush')
external JSPromise<JSString> _enableOrderPush(JSString key);

@JS('gpmDisableOrderPush')
external JSPromise<JSAny?> _disableOrderPush();

@JS('gpmTakeVerificationQueue')
external JSBoolean _takeVerificationQueue();

@JS('gpmTakeOrderChange')
external JSString? _takeOrderChange();

Future<String> prepareOrderPush(String publicKey) async =>
    (await _prepareOrderPush(publicKey.toJS).toDart).toDart;

Future<String> enableOrderPush(String publicKey) async =>
    (await _enableOrderPush(publicKey.toJS).toDart).toDart;

Future<void> disableOrderPush() async {
  await _disableOrderPush().toDart;
}

String? takeOrderChangeLink() => _takeOrderChange()?.toDart;

bool takeVerificationQueueLink() => _takeVerificationQueue().toDart;

@JS('gpmTakeAssignmentOrder')
external JSString? _takeAssignmentOrder();

String? takeAssignmentOrderLink() => _takeAssignmentOrder()?.toDart;
