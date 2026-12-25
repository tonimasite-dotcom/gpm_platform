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
    this.companyAccess,
    this.assignmentOwner = false,
  }) : assert(companyAccess == null || assignmentOwner);

  final Future<bool>? companyAccess;
  final bool assignmentOwner;

  @override
  State<WorkerOrderPushButton> createState() => _WorkerOrderPushButtonState();
}

class _WorkerOrderPushButtonState extends State<WorkerOrderPushButton> {
  String? _publicKey;
  bool? _enabled;
  bool? _documents;
  bool _company = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    if (kIsWeb && gpmApi.requiresAuth) _prepare();
  }

  Future<void> _prepare() async {
    final session = gpmApi.sessionRevision;
    try {
      Map<String, dynamic>? settings;
      Map<String, dynamic>? documents;
      try {
        settings = widget.assignmentOwner
            ? await getAssignmentPushSettings(gpmApi)
            : await gpmApi.getOrderPushSettings();
      } catch (_) {
        // A failure on one topic should not prevent use of the other.
      }
      final company = await widget.companyAccess == true;
      if (!mounted || session != gpmApi.sessionRevision) return;
      if (company) {
        try {
          documents = await gpmApi.getVerificationPushSettings();
        } catch (_) {
          // Unavailable topics have no switch until the next session.
        }
      }
      final publicKey = settings?['public_key'] ?? documents?['public_key'];
      if (publicKey is! String || !mounted || session != gpmApi.sessionRevision) {
        return;
      }
      final device = await prepareOrderPush(publicKey);
      if (!mounted || session != gpmApi.sessionRevision || device == 'unsupported') {
        return;
      }
      // Both topics share a single browser subscription.
      bool? active(Map<String, dynamic>? topic) {
        if (topic == null || topic['public_key'] != publicKey) return null;
        return topic['enabled'] == true && device == 'subscribed';
      }

      setState(() {
        _publicKey = publicKey;
        _company = company;
        _enabled = active(settings);
        _documents = active(documents);
      });
    } catch (_) {
      // The order list remains available when this browser cannot use push.
    }
  }

  Future<void> _toggle({bool documents = false}) async {
    final session = gpmApi.sessionRevision;
    final wasEnabled = documents ? _documents : _enabled;
    if (_busy || wasEnabled == null) return;
    void update(bool value) {
      if (!mounted || session != gpmApi.sessionRevision) return;
      setState(() {
        if (documents) {
          _documents = value;
        } else {
          _enabled = value;
        }
      });
    }

    setState(() => _busy = true);
    try {
      if (wasEnabled) {
        var keepDevice = false;
        if (documents) {
          keepDevice = await unsubscribeFromVerificationPushKeepingDevice(gpmApi);
        } else if (widget.assignmentOwner) {
          keepDevice = await unsubscribeFromAssignmentPush(gpmApi);
        } else {
          await gpmApi.unsubscribeFromOrderPush();
        }
        if (!mounted || session != gpmApi.sessionRevision) return;
        update(false);
        if (!keepDevice) await disableOrderPush();
      } else {
        final data = await enableOrderPush(_publicKey!);
        if (!mounted || session != gpmApi.sessionRevision) return;
        final subscription = jsonDecode(data) as Map<String, dynamic>;
        if (documents) {
          await gpmApi.subscribeToVerificationPush(subscription);
        } else if (widget.assignmentOwner) {
          await subscribeToAssignmentPush(gpmApi, subscription);
        } else {
          await gpmApi.subscribeToOrderPush(subscription);
        }
        update(true);
      }
    } catch (_) {
      if (!mounted || session != gpmApi.sessionRevision) return;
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
    if (_company) {
      return LogistPushMenu(
        assignments: _enabled,
        documents: _documents,
        onAssignments: _busy ? null : () => _toggle(),
        onDocuments: _busy ? null : () => _toggle(documents: true),
      );
    }
    return OrderPushBell(
      subscribed: _enabled == true,
      assignmentOwner: widget.assignmentOwner,
      onPressed: _busy ? null : () => _toggle(),
    );
  }
}

/// One header bell. Each switch directly invokes its own browser gesture.
class LogistPushMenu extends StatelessWidget {
  const LogistPushMenu({
    super.key,
    required this.assignments,
    required this.documents,
    required this.onAssignments,
    required this.onDocuments,
  });

  final bool? assignments;
  final bool? documents;
  final VoidCallback? onAssignments;
  final VoidCallback? onDocuments;

  Widget _item(String title, bool? enabled, VoidCallback? action) {
    return SwitchListTile.adaptive(
      value: enabled == true,
      onChanged: enabled == null || action == null ? null : (_) => action(),
      activeThumbColor: GpmColors.business,
      activeTrackColor: const Color(0xFFA8DFD5),
      inactiveTrackColor: GpmColors.page,
      inactiveThumbColor: GpmColors.muted,
      title: Text(
        title,
        style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
      ),
      subtitle: enabled == null ? const Text('Недоступно') : null,
    );
  }

  @override
  Widget build(BuildContext context) {
    final screen = MediaQuery.sizeOf(context).width;
    final available = screen - 48;
    final width = available < 328 ? available : 328.0;
    return MenuAnchor(
      alignmentOffset: Offset(-width + (screen < 420 ? 48 : 0), 6),
      style: MenuStyle(
        elevation: const WidgetStatePropertyAll(0),
        side: const WidgetStatePropertyAll(BorderSide(color: GpmColors.line)),
        backgroundColor: const WidgetStatePropertyAll(GpmColors.surface),
        padding: const WidgetStatePropertyAll(EdgeInsets.symmetric(vertical: 6)),
        shape: WidgetStatePropertyAll(
          RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
        ),
        alignment: AlignmentDirectional.bottomEnd,
      ),
      menuChildren: [
        SizedBox(
          width: width,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              const Padding(
                padding: EdgeInsets.fromLTRB(16, 10, 16, 6),
                child: Text(
                  'Уведомления',
                  style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
                ),
              ),
              _item('Об отказах от заявок', assignments, onAssignments),
              const Divider(height: 1, indent: 16, endIndent: 16),
              _item('О паспортах', documents, onDocuments),
            ],
          ),
        ),
      ],
      builder: (context, controller, _) => OrderPushBell(
        subscribed: assignments == true || documents == true,
        assignmentOwner: true,
        preferences: true,
        onPressed: () {
          if (controller.isOpen) {
            controller.close();
          } else {
            controller.open();
          }
        },
      ),
    );
  }
}

class OrderPushBell extends StatelessWidget {
  const OrderPushBell({
    super.key,
    required this.subscribed,
    this.preferences = false,
    required this.assignmentOwner,
    required this.onPressed,
  });

  final bool subscribed;
  final bool preferences;
  final bool assignmentOwner;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final topic = assignmentOwner ? 'об отказах' : 'о заявках';
    final action = preferences
        ? 'Настроить уведомления'
        : subscribed
            ? 'Выключить уведомления $topic'
            : 'Включить уведомления $topic';
    final status = subscribed ? 'Вкл' : 'Выкл';
    final ink = subscribed ? GpmColors.business : GpmColors.graphite;
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact = MediaQuery.sizeOf(context).width < 600 ||
            constraints.maxWidth < 24 * MediaQuery.textScalerOf(context).scale(14);
        return Semantics(
          label: preferences ? 'Уведомления, $status' : 'Уведомления $topic',
          toggled: preferences ? null : subscribed,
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
              label: ExcludeSemantics(
                child: Text(compact ? status : preferences ? 'Уведомления · $status' : action),
              ),
            ),
          ),
        );
      },
    );
  }
}
