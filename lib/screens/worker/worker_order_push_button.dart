import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../services/order_push_platform.dart';
import '../../services/assignment_push_api.dart';
import '../../theme/gpm_theme.dart';

class WorkerOrderPushButton extends StatefulWidget {
  const WorkerOrderPushButton({
    super.key,
    this.verification = false,
    this.assignmentOwner = false,
  }) : assert(!verification || !assignmentOwner);

  final bool verification;
  final bool assignmentOwner;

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
    final session = gpmApi.sessionRevision;
    try {
      final settings = widget.verification
          ? await gpmApi.getVerificationPushSettings()
          : widget.assignmentOwner
              ? await getAssignmentPushSettings(gpmApi)
              : await gpmApi.getOrderPushSettings();
      final publicKey = settings['public_key'];
      if (publicKey is! String || !mounted || session != gpmApi.sessionRevision) {
        return;
      }
      final device = await prepareOrderPush(publicKey);
      if (!mounted || session != gpmApi.sessionRevision || device == 'unsupported') {
        return;
      }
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
        var keepDevice = false;
        if (widget.verification) {
          keepDevice = await unsubscribeFromVerificationPushKeepingDevice(gpmApi);
        } else if (widget.assignmentOwner) {
          keepDevice = await unsubscribeFromAssignmentPush(gpmApi);
        } else {
          await gpmApi.unsubscribeFromOrderPush();
        }
        if (!mounted || session != gpmApi.sessionRevision) return;
        setState(() => _enabled = false);
        if (!keepDevice) await disableOrderPush();
      } else {
        final data = await enableOrderPush(_publicKey!);
        if (!mounted || session != gpmApi.sessionRevision) return;
        final subscription = jsonDecode(data) as Map<String, dynamic>;
        if (widget.verification) {
          await gpmApi.subscribeToVerificationPush(subscription);
        } else if (widget.assignmentOwner) {
          await subscribeToAssignmentPush(gpmApi, subscription);
        } else {
          await gpmApi.subscribeToOrderPush(subscription);
        }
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
    if (!widget.verification) {
      return OrderPushBell(
        subscribed: _enabled,
        assignmentOwner: widget.assignmentOwner,
        onPressed: _busy ? null : _toggle,
      );
    }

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
            _enabled
                ? 'Выключить уведомления о паспортах'
                : 'Включить уведомления о паспортах',
          ),
        ),
      ),
    );
  }
}

/// One tap still starts the browser subscription directly from a user gesture.
class OrderPushBell extends StatelessWidget {
  const OrderPushBell({
    super.key,
    required this.subscribed,
    required this.assignmentOwner,
    required this.onPressed,
  });

  final bool subscribed;
  final bool assignmentOwner;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final topic = assignmentOwner ? 'об отказах' : 'о заявках';
    final action = subscribed
        ? 'Выключить уведомления $topic'
        : 'Включить уведомления $topic';
    final status = subscribed ? 'Вкл' : 'Выкл';
    final ink = subscribed ? GpmColors.business : GpmColors.graphite;
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact = MediaQuery.sizeOf(context).width < 600 ||
            constraints.maxWidth < 24 * MediaQuery.textScalerOf(context).scale(14);
        return Semantics(
          label: 'Уведомления $topic',
          toggled: subscribed,
          hint: action,
          child: Tooltip(
            message: action,
            excludeFromSemantics: true,
            child: TextButton.icon(
              onPressed: onPressed,
              style: TextButton.styleFrom(
                foregroundColor: ink,
                backgroundColor: subscribed ? GpmColors.mint : GpmColors.page,
                minimumSize: const Size(48, 36),
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                tapTargetSize: MaterialTapTargetSize.padded,
                visualDensity: VisualDensity.standard,
                textStyle: TextStyle(
                  fontFamily: 'Manrope',
                  fontWeight: FontWeight.w700,
                  fontSize: compact ? 12 : 14,
                ),
              ),
              icon: onPressed == null
                  ? SizedBox.square(
                      dimension: 20,
                      child: CircularProgressIndicator(strokeWidth: 2, color: ink),
                    )
                  : Icon(
                      subscribed
                          ? Icons.notifications_active_outlined
                          : Icons.notifications_off_outlined,
                      size: 21,
                    ),
              label: ExcludeSemantics(child: Text(compact ? status : action)),
            ),
          ),
        );
      },
    );
  }
}
