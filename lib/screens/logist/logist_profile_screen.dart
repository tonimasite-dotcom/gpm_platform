import '../../registration/registration_phone_input.dart';
import 'dart:convert';

import 'package:flutter/material.dart';
import '../../widgets/adaptive_buttons.dart';
import '../../widgets/company_logist_crm_id_card.dart';

import '../../main.dart' show gpmApi;
import '../../services/demo_storage.dart';
import '../../theme/gpm_theme.dart';
import '../../widgets/display_settings.dart';
import '../../widgets/quick_start_guide.dart';
import 'worker_verification_screen.dart';

class LogistProfileScreen extends StatefulWidget {
  const LogistProfileScreen({super.key});

  @override
  State<LogistProfileScreen> createState() => _LogistProfileScreenState();
}

class _LogistProfileScreenState extends State<LogistProfileScreen> {
  static const _storageKey = 'gpm.logist.profile.v1';

  final _formKey = GlobalKey<FormState>();
  final _nameController = TextEditingController(text: 'Демо Логист');
  final _phoneController = TextEditingController();
  final _emailController = TextEditingController(text: 'logist@gpm.ru');
  final _cityController = TextEditingController(text: 'Москва');
  final _maxOrdersController = TextEditingController(text: '25');
  final _commentController = TextEditingController();

  String _department = 'operations';
  String _accessLevel = 'standard';
  bool _canPublishOrders = true;
  bool _canApproveWorkers = true;
  bool _notifyNewOrders = true;
  bool _profileLoaded = false;
  int? _crmLogistId;

  @override
  void initState() {
    super.initState();
    _loadProfile();
  }

  @override
  void dispose() {
    _nameController.dispose();
    _phoneController.dispose();
    _emailController.dispose();
    _cityController.dispose();
    _maxOrdersController.dispose();
    _commentController.dispose();
    super.dispose();
  }

  Future<void> _loadProfile() async {
    try {
      Map<String, dynamic> data = {};
      if (gpmApi.isApiMode) {
        data = await gpmApi.getMyProfile();
      } else {
        final raw = readDemoValue(_storageKey);
        if (raw != null) {
          data = jsonDecode(raw) as Map<String, dynamic>;
        }
      }
      _crmLogistId = data['is_gpm_company_logist'] == true
          ? int.tryParse(data['crm_logist_id']?.toString() ?? '')
          : null;
      _department = data['department']?.toString() ?? _department;
      _accessLevel = data['access_level']?.toString() ?? _accessLevel;
      _canPublishOrders = data['can_publish_orders'] != false;
      _canApproveWorkers = data['can_approve_workers'] != false;
      _notifyNewOrders = data['notify_new_orders'] != false;
      _nameController.text =
          data['display_name']?.toString() ??
          data['name']?.toString() ??
          _nameController.text;
      _phoneController.text = phoneForDisplay(data['phone']?.toString() ?? '');
      _emailController.text =
          data['email']?.toString() ?? _emailController.text;
      final cities = data['cities'];
      _cityController.text = cities is List
          ? cities.join(', ')
          : cities?.toString() ?? _cityController.text;
      _maxOrdersController.text =
          data['max_orders']?.toString() ?? _maxOrdersController.text;
      _commentController.text = data['comment']?.toString() ?? '';
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Не удалось загрузить профиль логиста'),
            backgroundColor: Colors.red,
          ),
        );
      }
    }
    if (mounted) setState(() => _profileLoaded = true);
  }

  Future<void> _saveProfile() async {
    if (!_formKey.currentState!.validate()) return;

    final data = <String, dynamic>{
      'department': _department,
      'notify_new_orders': _notifyNewOrders,
      'display_name': _nameController.text.trim(),
      'phone': phoneForDisplay(_phoneController.text.trim()),
      'email': _emailController.text.trim(),
      'cities': _cityController.text
          .split(',')
          .map((item) => item.trim())
          .where((item) => item.isNotEmpty)
          .toList(),
      'max_orders': int.tryParse(_maxOrdersController.text.trim()),
    };
    try {
      if (gpmApi.isApiMode) {
        await gpmApi.updateMyProfile(data);
      } else {
        writeDemoValue(
          _storageKey,
          jsonEncode({
            ...data,
            'name': data['display_name'],
            'cities': _cityController.text.trim(),
            'access_level': _accessLevel,
            'can_publish_orders': _canPublishOrders,
            'can_approve_workers': _canApproveWorkers,
            'comment': _commentController.text.trim(),
          }),
        );
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Профиль логиста сохранен'),
          backgroundColor: Colors.green,
        ),
      );
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Не удалось сохранить профиль логиста'),
          backgroundColor: Colors.red,
        ),
      );
    }
  }

  String? _required(String? value, String message) {
    return value == null || value.trim().isEmpty ? message : null;
  }

  String? _positiveInt(String? value) {
    final parsed = int.tryParse(value?.trim() ?? '');
    return parsed == null || parsed <= 0 ? 'Укажите число больше 0' : null;
  }

  @override
  Widget build(BuildContext context) {
    if (!_profileLoaded) {
      return const Center(child: CircularProgressIndicator());
    }

    return Material(
      color: Colors.transparent,
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Form(
          key: _formKey,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _ProfileHeader(
                icon: Icons.support_agent,
                title: 'Кабинет логиста',
                subtitle: 'Проверьте рабочие контакты и город.',
              ),
              const SizedBox(height: 16),
              QuickStartGuide(
                actions: [
                  if (_crmLogistId != null)
                    const GuideAction(
                      icon: Icons.assignment_outlined,
                      title: 'Найти заявку из TS',
                      preview: 'CRM ID и заказы',
                      instruction:
                          'Назначьте заявку на свой CRM ID в TS. Когда заявка '
                          'появится в GPM, откройте ее в разделе «Заказы».',
                    )
                  else
                    const GuideAction(
                      icon: Icons.add_task,
                      title: 'Опубликовать заказ',
                      preview: 'Создать черновик',
                      instruction:
                          'В разделе «Заказы» нажмите «Создать», заполните черновик '
                          'и нажмите «Опубликовать».',
                    ),
                  const GuideAction(
                    icon: Icons.group_outlined,
                    title: 'Назначить исполнителей',
                    preview: 'Отклики и чат заявки',
                    instruction:
                        'Откройте «Отклики исполнителей». Подтвердите выбранные '
                        'отклики. Детали смены обсудите в чате заявки.',
                  ),
                  const GuideAction(
                    icon: Icons.schedule,
                    title: 'Проверить табель',
                    preview: 'Приход, уход, спорные отметки',
                    instruction:
                        'В деталях заявки проверьте отметки прихода и ухода. '
                        'В QR-табеле разберите спорные отметки, если они появятся.',
                  ),
                  if (_crmLogistId != null)
                    const GuideAction(
                      icon: Icons.verified_user_outlined,
                      title: 'Проверить документы',
                      preview: 'Паспорт и НПД',
                      instruction:
                          'Паспорт и НПД исполнителей проверяйте в разделе '
                          '«Проверка документов».',
                    ),
                  const GuideAction(
                    icon: Icons.task_alt,
                    title: 'Принять работу',
                    preview: 'Оценка и приемка',
                    instruction:
                        'Когда заявка перейдет в «На подтверждении», оцените '
                        'каждого исполнителя и нажмите «Принять выполненную работу».',
                  ),
                ],
              ),
              const SizedBox(height: 16),
              const DisplaySettings(),
              const SizedBox(height: 16),
              CompanyLogistCrmIdCard(crmId: _crmLogistId),
              if (gpmApi.isApiMode && _crmLogistId != null) ...[
                OutlinedButton(
                  onPressed: () => Navigator.of(context).push<void>(
                    MaterialPageRoute(
                      builder: (_) => const WorkerVerificationScreen(),
                    ),
                  ),
                  child: const GpmButtonContent(
                    icon: Icon(Icons.verified_user_outlined),
                    label: Text('Проверка документов'),
                  ),
                ),
                const SizedBox(height: 16),
              ],
              TextFormField(
                controller: _nameController,
                decoration: const InputDecoration(
                  labelText: 'ФИО',
                  border: OutlineInputBorder(),
                ),
                validator: (value) => _required(value, 'Укажите ФИО'),
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _phoneController,
                keyboardType: TextInputType.phone,
                inputFormatters: const [RegistrationPhoneFormatter('RU')],
                autofillHints: const [AutofillHints.telephoneNumber],
                decoration: const InputDecoration(
                  labelText: 'Телефон',
                  border: OutlineInputBorder(),
                ),
                validator: (value) => russianPhoneError(value, required: false),
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: _department,
                decoration: const InputDecoration(
                  labelText: 'Отдел',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(
                    value: 'operations',
                    child: Text('Операционный отдел'),
                  ),
                  DropdownMenuItem(
                    value: 'key_accounts',
                    child: Text('Ключевые клиенты'),
                  ),
                  DropdownMenuItem(
                    value: 'quality',
                    child: Text('Контроль качества'),
                  ),
                ],
                onChanged: (value) {
                  if (value == null) return;
                  setState(() => _department = value);
                },
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _cityController,
                decoration: const InputDecoration(
                  labelText: 'Города и районы',
                  hintText: 'Например: Москва, Химки, Красногорск',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _maxOrdersController,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  labelText: 'Лимит активных заявок',
                  border: OutlineInputBorder(),
                ),
                validator: _positiveInt,
              ),
              const SizedBox(height: 16),
              const Text(
                'Уровень доступа',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              GpmSegmentedButton<String>(
                segments: const [
                  ButtonSegment(value: 'standard', label: Text('Стандарт')),
                  ButtonSegment(value: 'senior', label: Text('Старший')),
                  ButtonSegment(value: 'admin', label: Text('Админ')),
                ],
                selected: {_accessLevel},
                onSelectionChanged: gpmApi.isApiMode
                    ? null
                    : (selection) {
                        setState(() => _accessLevel = selection.first);
                      },
              ),
              const SizedBox(height: 12),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Может публиковать заявки'),
                value: _canPublishOrders,
                onChanged: gpmApi.isApiMode
                    ? null
                    : (value) {
                        setState(() => _canPublishOrders = value);
                      },
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Может согласовывать исполнителей'),
                value: _canApproveWorkers,
                onChanged: gpmApi.isApiMode
                    ? null
                    : (value) {
                        setState(() => _canApproveWorkers = value);
                      },
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Уведомлять о новых заявках'),
                value: _notifyNewOrders,
                onChanged: (value) {
                  setState(() => _notifyNewOrders = value);
                },
              ),
              if (!gpmApi.isApiMode) ...[
                const SizedBox(height: 12),
                TextFormField(
                  controller: _commentController,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Внутренняя заметка',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
              const SizedBox(height: 20),
              FilledButton(
                onPressed: _saveProfile,
                child: const GpmButtonContent(
                  icon: Icon(Icons.save_outlined),
                  label: Text('Сохранить профиль'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ProfileHeader extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;

  const _ProfileHeader({
    required this.icon,
    required this.title,
    required this.subtitle,
  });

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: GpmColors.surface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: GpmColors.line),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Row(
          children: [
            CircleAvatar(
              backgroundColor: GpmColors.red,
              foregroundColor: Colors.white,
              child: Icon(icon),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: Theme.of(context).textTheme.titleLarge),
                  const SizedBox(height: 4),
                  Text(subtitle),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
