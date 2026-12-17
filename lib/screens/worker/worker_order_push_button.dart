import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/order_push_platform.dart';

class WorkerOrderPushButton extends StatefulWidget {
  const WorkerOrderPushButton({super.key});

  @override
  State<WorkerOrderPushButton> createState() => _WorkerOrderPushButtonState();
}

class _WorkerOrderPushButtonState extends State<WorkerOrderPushButton> {
  String? _publicKey;
  bool _enabled = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    if (kIsWeb && gpmApi.requiresAuth) _prepare();
  }

  Future<void> _prepare() async {
    try {
      final settings = await gpmApi.getOrderPushSettings();
      final publicKey = settings['public_key'];
      if (publicKey is! String || !mounted) return;
      final device = await prepareOrderPush(publicKey);
      if (!mounted || device == 'unsupported') return;
      setState(() {
        _publicKey = publicKey;
        _enabled = settings['enabled'] == true && device == 'subscribed';
      });
    } catch (_) {
      // The order list remains available when this browser cannot use push.
    }
  }

  Future<void> _toggle() async {
    final session = gpmApi.sessionRevision;
    final wasEnabled = _enabled;
    setState(() => _busy = true);
    try {
      if (wasEnabled) {
        await gpmApi.unsubscribeFromOrderPush();
        if (!mounted) return;
        setState(() => _enabled = false);
        await disableOrderPush();
      } else {
        final data = await enableOrderPush(_publicKey!);
        if (!mounted || session != gpmApi.sessionRevision) return;
        await gpmApi.subscribeToOrderPush(
          jsonDecode(data) as Map<String, dynamic>,
        );
        if (mounted) setState(() => _enabled = true);
      }
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            wasEnabled
                ? 'Не удалось отключить уведомления. Попробуйте снова.'
                : 'Не удалось включить уведомления. Проверьте разрешение для GPM в браузере.',
          ),
        ),
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_publicKey == null) return const SizedBox.shrink();

    return Align(
      alignment: Alignment.centerRight,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12),
        child: TextButton.icon(
          onPressed: _busy ? null : _toggle,
          icon: Icon(
            _enabled ? Icons.notifications_off_outlined : Icons.notifications_active_outlined,
          ),
          label: Text(
            _enabled ? 'Выключить уведомления о правках' : 'Включить уведомления о правках',
          ),
        ),
      ),
    );
  }
}
