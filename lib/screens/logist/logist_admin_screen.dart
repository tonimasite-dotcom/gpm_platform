import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../main.dart' show gpmApi;

/// Administrative settings are returned by dedicated server-guarded endpoints.
class LogistAdminScreen extends StatefulWidget {
  const LogistAdminScreen({super.key});

  @override
  State<LogistAdminScreen> createState() => _LogistAdminScreenState();
}

class _LogistAdminScreenState extends State<LogistAdminScreen> {
  late Future<List<Map<String, dynamic>>> _logists;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _logists = gpmApi.getAdminLogists();
  }

  void _reload() => setState(() => _logists = gpmApi.getAdminLogists());

  Future<void> _edit(Map<String, dynamic> logist) async {
    if (_saving || logist['is_gpm_admin'] == true) return;
    final crmId = int.tryParse(logist['crm_logist_id'].toString());
    if (crmId == null) return;
    final revision = gpmApi.sessionRevision;
    final policy = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => _PolicyDialog(logist: logist),
    );
    if (!mounted || policy == null || revision != gpmApi.sessionRevision) return;
    setState(() => _saving = true);
    try {
      await gpmApi.updateAdminLogistPolicy(crmId, policy);
      if (!mounted || revision != gpmApi.sessionRevision) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Настройки сохранены')),
      );
      _reload();
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Не удалось сохранить настройки')),
      );
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Управление логистами')),
      body: FutureBuilder<List<Map<String, dynamic>>>(
        future: _logists,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) {
            return Center(
              child: TextButton(
                onPressed: _reload,
                child: const Text('Нет доступа или не удалось загрузить. Повторить'),
              ),
            );
          }
          final logists = snapshot.data ?? [];
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              for (final logist in logists)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          '${logist['display_name']}',
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 4),
                        Text('CRM ID: #${logist['crm_logist_id']}'),
                        const SizedBox(height: 8),
                        if (logist['is_gpm_admin'] == true)
                          const Text('Администратор')
                        else ...[
                          Text(
                            'Лимит активных заявок: ${logist['max_orders'] ?? 'Без ограничений'}',
                          ),
                          const SizedBox(height: 8),
                          OutlinedButton(
                            onPressed: _saving ? null : () => _edit(logist),
                            child: const Text('Настроить'),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
            ],
          );
        },
      ),
    );
  }
}

class _PolicyDialog extends StatefulWidget {
  const _PolicyDialog({required this.logist});

  final Map<String, dynamic> logist;

  @override
  State<_PolicyDialog> createState() => _PolicyDialogState();
}

class _PolicyDialogState extends State<_PolicyDialog> {
  final _form = GlobalKey<FormState>();
  late final _limit = TextEditingController(
    text: widget.logist['max_orders']?.toString() ?? '',
  );
  late bool _publish = widget.logist['can_publish_orders'] != false;
  late bool _approve = widget.logist['can_approve_workers'] != false;
  late bool _notify = widget.logist['notify_new_orders'] != false;

  @override
  void dispose() {
    _limit.dispose();
    super.dispose();
  }

  void _save() {
    if (_form.currentState?.validate() != true) return;
    Navigator.of(context).pop({
      'max_orders': int.tryParse(_limit.text.trim()),
      'can_publish_orders': _publish,
      'can_approve_workers': _approve,
      'notify_new_orders': _notify,
    });
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('${widget.logist['display_name']}'),
      scrollable: true,
      content: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextFormField(
              controller: _limit,
              keyboardType: TextInputType.number,
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              decoration: const InputDecoration(
                labelText: 'Лимит активных заявок',
                hintText: 'Без ограничений',
                helperText: 'Пустое поле — без ограничений. Новые заявки сверх лимита блокируются.',
                helperMaxLines: 3,
              ),
              validator: (value) {
                if ((value ?? '').trim().isEmpty) return null;
                final limit = int.tryParse(value!.trim());
                return limit != null && limit > 0 && limit <= 1000000
                    ? null
                    : 'Укажите положительный лимит';
              },
            ),
            const SizedBox(height: 12),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Может публиковать заявки'),
              value: _publish,
              onChanged: (value) => setState(() => _publish = value),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Может согласовывать исполнителей'),
              value: _approve,
              onChanged: (value) => setState(() => _approve = value),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Уведомлять о поступлении заявок из CRM'),
              subtitle: const Text('Только новые заявки этого логиста. Остальные уведомления приходят независимо.'),
              value: _notify,
              onChanged: (value) => setState(() => _notify = value),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Отмена'),
        ),
        FilledButton(onPressed: _save, child: const Text('Сохранить')),
      ],
    );
  }
}
