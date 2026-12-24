import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../widgets/worker_rating.dart';
import '../ratings/worker_rating_screen.dart';

String _declineInfo(Map item) {
  final date = DateTime.tryParse(item['decided_at'].toString())?.toLocal();
  final minutes = item['minutes_left'];
  final reason = (item['reason'] ?? '').toString();
  return [
    if (date != null) date.toString().substring(0, 16),
    if (minutes is int)
      minutes >= 0 ? 'До начала $minutes мин.' : 'После начала ${-minutes} мин.',
    reason.isEmpty ? 'Причина не указана' : reason,
  ].join('\n');
}

class WorkerProfileReviewScreen extends StatefulWidget {
  final String workerId;

  const WorkerProfileReviewScreen({super.key, required this.workerId});

  @override
  State<WorkerProfileReviewScreen> createState() =>
      _WorkerProfileReviewScreenState();
}

class _WorkerProfileReviewScreenState extends State<WorkerProfileReviewScreen> {
  Map<String, dynamic>? _profile;
  String? _error;
  bool _saving = false;
  String _employment = 'contract';
  bool? _nationality;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final profile = await gpmApi.getWorkerProfile(widget.workerId);
      if (!mounted) return;
      setState(() {
        _profile = profile;
        _nationality = profile?['nationality'] as bool?;
        _employment = profile?['employment_type'] == 'state'
            ? 'state'
            : 'contract';
      });
    } catch (_) {
      if (mounted) setState(() => _error = 'Не удалось загрузить профиль');
    }
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      await gpmApi.updateWorkerStaffProfile(widget.workerId, {
        'employment_type': _employment,
        if (_nationality != null) 'nationality': _nationality,
      });
      if (mounted) Navigator.pop(context, true);
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Не удалось сохранить профиль')),
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final profile = _profile;
    return Scaffold(
      appBar: AppBar(title: const Text('Профиль исполнителя')),
      body: _error != null
          ? Center(child: Text(_error!))
          : profile == null
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Text(
                  profile['display_name']?.toString() ??
                      profile['full_name']?.toString() ??
                      'Исполнитель',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 12),
                Text(profile['phone_number']?.toString() ?? ''),
                const SizedBox(height: 12),
                Text(workerRatingSummary(profile)),
                const WorkerRatingRules(),
                if ((profile['declines'] as List? ?? const []).isNotEmpty)
                  ExpansionTile(
                    title: const Text('Отказы после назначения'),
                    children: [
                      for (final item in (profile['declines'] as List).whereType<Map>())
                        ListTile(
                          title: Text('Заявка № ${item['order_id']}'),
                          subtitle: Text(_declineInfo(item)),
                        ),
                    ],
                  ),
                OutlinedButton(
                  onPressed: () async {
                    await Navigator.push<void>(
                      context,
                      MaterialPageRoute(
                        builder: (_) => WorkerRatingScreen(
                          workerId: widget.workerId,
                          workerName:
                              profile['display_name']?.toString() ??
                              'Исполнитель',
                        ),
                      ),
                    );
                    try {
                      final fresh = await gpmApi.getWorkerProfile(
                        widget.workerId,
                      );
                      if (mounted && fresh != null) {
                        setState(() {
                          for (final field in [
                            'rating',
                            'success_requests',
                            'fail_requests',
                            'rating_summary',
                          ]) {
                            if (fresh.containsKey(field)) {
                              _profile![field] = fresh[field];
                            }
                          }
                        });
                      }
                    } catch (_) {
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(
                            content: Text('Не удалось обновить баллы'),
                          ),
                        );
                      }
                    }
                  },
                  child: const Text('Рейтинг, история и обращения'),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<bool>(
                  isExpanded: true,
                  initialValue: _nationality,
                  decoration: const InputDecoration(labelText: 'Гражданство'),
                  hint: const Text('Не указано'),
                  items: const [
                    DropdownMenuItem(value: true, child: Text('РФ')),
                    DropdownMenuItem(value: false, child: Text('Не РФ')),
                  ],
                  onChanged: _saving
                      ? null
                      : (value) => setState(() => _nationality = value),
                ),
                const SizedBox(height: 12),
                Text(
                  profile['identity_status'] == 'verified'
                      ? 'Паспорт подтвержден'
                      : 'Паспорт не подтвержден',
                ),
                if (_nationality != null &&
                    _nationality != profile['nationality']) ...[
                  const SizedBox(height: 6),
                  const Text(
                    'После изменения гражданства потребуется повторное подтверждение паспорта.',
                  ),
                ],
                const SizedBox(height: 16),
                DropdownButtonFormField<String>(
                  isExpanded: true,
                  initialValue: _employment,
                  decoration: const InputDecoration(labelText: 'Тип занятости'),
                  items: const [
                    DropdownMenuItem(
                      value: 'contract',
                      child: Text('Наемник'),
                    ),
                    DropdownMenuItem(
                      value: 'state',
                      child: Text('Штатный'),
                    ),
                  ],
                  onChanged: _saving
                      ? null
                      : (value) => setState(() => _employment = value!),
                ),
                const SizedBox(height: 20),
                FilledButton(
                  onPressed: _saving ? null : _save,
                  child: Text(_saving ? 'Сохранение…' : 'Сохранить'),
                ),
              ],
            ),
    );
  }
}
