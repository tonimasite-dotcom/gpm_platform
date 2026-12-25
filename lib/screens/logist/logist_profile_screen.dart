import '../../registration/registration_phone_input.dart';
import 'dart:convert';

import 'package:flutter/material.dart';
import '../../widgets/adaptive_buttons.dart';
import '../../widgets/company_logist_crm_id_card.dart';

import '../../main.dart' show gpmApi;
import '../../services/demo_storage.dart';
import '../../widgets/display_settings.dart';
import '../../widgets/profile_field_theme.dart';
import '../../widgets/quick_start_guide.dart';
import 'logist_admin_screen.dart';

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
  final _commentController = TextEditingController();

  String _department = 'operations';
  bool _isAdmin = false;
  bool? _companyGuide;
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
      _companyGuide = data['is_gpm_company_logist'] == true;
      _crmLogistId = _companyGuide == true
          ? int.tryParse(data['crm_logist_id']?.toString() ?? '')
          : null;
      _department = data['department']?.toString() ?? _department;
      _isAdmin = gpmApi.isApiMode &&
          (_crmLogistId ?? 0) > 0 &&
          data['is_gpm_admin'] == true;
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
      'display_name': _nameController.text.trim(),
      'phone': phoneForDisplay(_phoneController.text.trim()),
      'email': _emailController.text.trim(),
      'cities': _cityController.text
          .split(',')
          .map((item) => item.trim())
          .where((item) => item.isNotEmpty)
          .toList(),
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

  @override
  Widget build(BuildContext context) {
    if (!_profileLoaded) {
      return const Center(child: CircularProgressIndicator());
    }

    return Material(
      color: Colors.transparent,
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: ProfileForm(
          formKey: _formKey,
          maxWidth: 780,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_companyGuide != null) ...[
                QuickStartGuide(
                  actions: [
                    if (_companyGuide == true)
                      GuideStep(
                        picture: GuidePicture.orders,
                        title: 'Найти заявку из TS',
                        instruction: (_crmLogistId ?? 0) > 0
                            ? 'Скопируйте свой ID для CRM из профиля. Укажите его '
                                  'в TS при отправке заявки в приложение. '
                                  'В GPM откройте заявку в разделе «Заказы».'
                            : 'Для получения заявок из TS нужен ID для CRM. '
                                  'Если его нет в профиле, обратитесь к администратору.',
                      )
                    else
                      const GuideStep(
                        picture: GuidePicture.orders,
                        title: 'Опубликовать заказ',
                        instruction:
                            'В разделе «Заказы» нажмите «Создать». Заполните '
                            'черновик, проверьте условия и нажмите «Опубликовать».',
                      ),
                    const GuideStep(
                      picture: GuidePicture.team,
                      title: 'Собрать команду',
                      instruction:
                          'Откройте «Отклики исполнителей» в заявке и подтвердите '
                          'выбранные отклики. Обсудите детали смены с исполнителями '
                          'в чате заявки.',
                    ),
                    const GuideStep(
                      picture: GuidePicture.clock,
                      title: 'Проверить табель',
                      instruction:
                          'В заявке проверьте время прихода и ухода каждого '
                          'исполнителя. Спорные отметки разберите в QR-табеле.',
                    ),
                    if (_companyGuide == true)
                      const GuideStep(
                        picture: GuidePicture.documents,
                        title: 'Проверить документы',
                        instruction:
                            'В разделе «Исполнители» нажмите «Проверка документов». '
                            'Откройте нужную анкету и проверьте паспорт и статус '
                            'самозанятости (НПД).',
                      ),
                    const GuideStep(
                      picture: GuidePicture.completion,
                      title: 'Принять работу',
                      instruction:
                          'В разделе «На подтверждении» откройте заявку. Поставьте '
                          'оценку каждому исполнителю и нажмите '
                          '«Принять выполненную работу».',
                    ),
                  ],
                ),
                const SizedBox(height: 16),
              ],
              const DisplaySettings(),
              const SizedBox(height: 16),
              CompanyLogistCrmIdCard(crmId: _crmLogistId),
              if (_isAdmin) ...[
                OutlinedButton(
                  onPressed: () => Navigator.of(context).push<void>(
                    MaterialPageRoute(
                      builder: (_) => const LogistAdminScreen(),
                    ),
                  ),
                  child: const GpmButtonContent(
                    icon: Icon(Icons.admin_panel_settings_outlined),
                    label: Text('Управление логистами'),
                  ),
                ),
                const SizedBox(height: 16),
              ],
              TextFormField(
                controller: _nameController,
                decoration: const InputDecoration(
                  labelText: 'ФИО',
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
                ),
                validator: (value) => russianPhoneError(value, required: false),
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email',
                ),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: _department,
                isExpanded: true,
                style: Theme.of(context).textTheme.bodyLarge,
                decoration: InputDecoration(
                  labelText: 'Отдел',
                  // Compact desktop controls already deduct vertical padding.
                  contentPadding: EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: Theme.of(context).visualDensity.vertical < 0 ? 12 : 6,
                  ),
                ),
                items: const [
                  DropdownMenuItem(
                    value: 'operations',
                    child: Text('Операционный отдел', overflow: TextOverflow.ellipsis),
                  ),
                  DropdownMenuItem(
                    value: 'key_accounts',
                    child: Text('Ключевые клиенты', overflow: TextOverflow.ellipsis),
                  ),
                  DropdownMenuItem(
                    value: 'quality',
                    child: Text('Контроль качества', overflow: TextOverflow.ellipsis),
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
                ),
              ),
              if (!gpmApi.isApiMode) ...[
                const SizedBox(height: 12),
                TextFormField(
                  controller: _commentController,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Внутренняя заметка',
                  ),
                ),
              ],
              const SizedBox(height: 12),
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
