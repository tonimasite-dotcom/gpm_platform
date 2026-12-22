Future<String> prepareOrderPush(String publicKey) async => 'unsupported';
Future<String> enableOrderPush(String publicKey) async => throw UnsupportedError(
  'Уведомления доступны в веб-приложении',
);
Future<void> disableOrderPush() async {}
String? takeOrderChangeLink() => null;

bool takeVerificationQueueLink() => false;

String? takeAssignmentOrderLink() => null;
