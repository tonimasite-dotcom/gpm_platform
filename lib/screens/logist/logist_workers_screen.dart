import 'dart:async';

import 'package:flutter/material.dart';

import '../../main.dart' show gpmApi;
import '../../theme/gpm_theme.dart';
import '../../widgets/worker_rating.dart';
import 'worker_profile_review_screen.dart';
import 'worker_verification_screen.dart';

class LogistWorkersScreen extends StatefulWidget {
  const LogistWorkersScreen({super.key});

  @override
  State<LogistWorkersScreen> createState() => _LogistWorkersScreenState();
}

class _LogistWorkersScreenState extends State<LogistWorkersScreen> {
  final _search = TextEditingController();
  final _workers = <Map<String, dynamic>>[];
  Timer? _debounce;
  int _revision = 0;
  int _offset = 0;
  bool _loading = false;
  bool _hasMore = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _searchChanged(String value) {
    _debounce?.cancel();
    ++_revision;
    _debounce = Timer(const Duration(milliseconds: 300), () => _load());
  }

  Future<void> _load({bool more = false}) async {
    if (more && _loading) return;
    _debounce?.cancel();
    final revision = ++_revision;
    final offset = more ? _offset : 0;
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _workers.clear();
        _hasMore = false;
        _offset = 0;
      }
    });
    try {
      final result = await gpmApi.getWorkerDirectory(
        query: _search.text,
        offset: offset,
      );
      if (!mounted || revision != _revision) return;
      final rows = result['workers'];
      if (rows is! List) {
        throw const FormatException('Invalid worker directory');
      }
      final workers = rows
          .map((row) => Map<String, dynamic>.from(row as Map))
          .toList();
      setState(() {
        _workers.addAll(workers);
        _offset = (result['next_offset'] as int?) ?? offset + workers.length;
        _hasMore = result['has_more'] == true;
      });
    } catch (_) {
      if (mounted && revision == _revision) {
        setState(() => _error = 'Не удалось загрузить исполнителей');
      }
    } finally {
      if (mounted && revision == _revision) {
        setState(() => _loading = false);
      }
    }
  }

  Future<void> _openVerificationQueue() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => const WorkerVerificationScreen()),
    );
    if (mounted) await _load();
  }

  Future<void> _openWorker(Map<String, dynamic> worker) async {
    final id = worker['id'].toString();
    final changed = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => WorkerProfileReviewScreen(workerId: id),
      ),
    );
    if (changed != true || !mounted) return;
    try {
      final profile = await gpmApi.getWorkerProfile(id);
      if (!mounted || profile == null) return;
      final index = _workers.indexWhere((row) => row['id'].toString() == id);
      if (index >= 0) {
        setState(() => _workers[index] = {..._workers[index], ...profile});
      }
    } catch (_) {
      if (mounted) await _load();
    }
  }

  Widget _heading() => Wrap(
    alignment: WrapAlignment.spaceBetween,
    crossAxisAlignment: WrapCrossAlignment.center,
    spacing: 6,
    children: [
      const Text(
        'Исполнители',
        style: TextStyle(
          fontWeight: FontWeight.w800,
          color: GpmColors.graphite,
          fontSize: 19,
        ),
      ),
      if (gpmApi.isApiMode)
        TextButton.icon(
          onPressed: _openVerificationQueue,
          style: TextButton.styleFrom(
            foregroundColor: GpmColors.business,
            backgroundColor: GpmColors.mint,
            minimumSize: const Size(48, 36),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            textStyle: const TextStyle(
              fontFamily: 'Manrope',
              fontSize: 12,
              fontWeight: FontWeight.w700,
            ),
          ),
          icon: const Icon(Icons.verified_user_outlined, size: 17),
          label: const Text('Проверка документов'),
        ),
    ],
  );

  Widget _searchBox() {
    const outline = OutlineInputBorder(
      borderRadius: BorderRadius.all(Radius.circular(13)),
      borderSide: BorderSide(color: GpmColors.line),
    );
    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: _search,
      builder: (context, value, _) => TextField(
        controller: _search,
        onChanged: _searchChanged,
        onSubmitted: (_) => _load(),
        textInputAction: TextInputAction.search,
        decoration: InputDecoration(
          hintText: 'Имя, логин или телефон',
          hintStyle: const TextStyle(fontSize: 14, color: GpmColors.muted),
          isDense: true,
          filled: true,
          fillColor: GpmColors.surface,
          contentPadding: const EdgeInsets.symmetric(vertical: 10, horizontal: 12),
          prefixIcon: const Icon(Icons.search_rounded, size: 21),
          prefixIconConstraints: const BoxConstraints(minWidth: 42, minHeight: 46),
          enabledBorder: outline,
          focusedBorder: outline.copyWith(
            borderSide: const BorderSide(color: GpmColors.business, width: 1.5),
          ),
          suffixIcon: value.text.isEmpty
              ? null
              : IconButton(
                  tooltip: 'Очистить поиск',
                  onPressed: () {
                    _search.clear();
                    _load();
                  },
                  icon: const Icon(Icons.close, size: 18),
                ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: () => _load(),
    child: ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: const EdgeInsets.fromLTRB(14, 8, 14, 16),
      children: [
        _heading(),
        const SizedBox(height: 6),
        _searchBox(),
        const SizedBox(height: 10),
        if (_loading) const LinearProgressIndicator(),
        if (_error != null) ...[
          Text(_error!),
          TextButton(
            onPressed: () => _load(),
            child: const Text('Повторить'),
          ),
        ],
        if (_workers.isEmpty && !_loading && _error == null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 32),
            child: Text(
              _search.text.trim().isEmpty
                  ? 'Исполнителей пока нет'
                  : 'Исполнители не найдены',
              textAlign: TextAlign.center,
            ),
          ),
        for (final worker in _workers)
          _DirectoryCard(
            key: ValueKey(worker['id']),
            worker: worker,
            onTap: () => _openWorker(worker),
          ),
        if (_hasMore)
          OutlinedButton(
            onPressed: _loading ? null : () => _load(more: true),
            child: const Text('Показать еще'),
          ),
      ],
    ),
  );
}

class _DirectoryCard extends StatelessWidget {
  const _DirectoryCard({super.key, required this.worker, required this.onTap});

  final Map<String, dynamic> worker;
  final VoidCallback onTap;

  String get _name {
    for (final field in ['display_name', 'username']) {
      final name = worker[field]?.toString().trim() ?? '';
      if (name.isNotEmpty) return name;
    }
    return 'Исполнитель';
  }

  Widget _identity() {
    final name = _name;
    final initials = name.split(RegExp(r'\s+')).take(2)
        .map((word) => word.characters.first.toUpperCase()).join();
    final phone = worker['phone_number']?.toString().trim() ?? '';
    final citizenship = switch (worker['nationality']) {
      null => 'Гражданство не указано',
      true => 'РФ',
      _ => 'Не РФ',
    };
    final type = worker['employment_type'] == 'state' ? 'Штатный' : 'Наемник';
    final inactive = worker['is_active'] == false;
    return Row(
      children: [
        ExcludeSemantics(
          child: CircleAvatar(
            radius: 21,
            backgroundColor: inactive ? GpmColors.page : GpmColors.mint,
            child: Padding(
              padding: const EdgeInsets.all(4),
              child: FittedBox(
                child: Text(
                  initials,
                  style: TextStyle(
                    color: inactive ? GpmColors.muted : GpmColors.business,
                    fontWeight: FontWeight.w800,
                    fontSize: 14,
                  ),
                ),
              ),
            ),
          ),
        ),
        const SizedBox(width: 11),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Tooltip(
                message: name,
                excludeFromSemantics: true,
                child: Text(
                  name,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontWeight: FontWeight.w800,
                    fontSize: 15,
                    height: 1.3,
                    color: GpmColors.graphite,
                  ),
                ),
              ),
              const SizedBox(height: 4),
              Wrap(
                spacing: 10,
                runSpacing: 2,
                children: [
                  if (phone.isNotEmpty)
                    Text(phone, style: const TextStyle(fontSize: 13)),
                  Text(
                    '$citizenship · $type',
                    style: const TextStyle(color: Color(0xFF53647A), fontSize: 12),
                  ),
                ],
              ),
              if (inactive)
                const Text(
                  'Аккаунт отключен',
                  style: TextStyle(color: GpmColors.redInk, fontWeight: FontWeight.w600),
                ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _stat(String field, String label, Color ink) => Text.rich(
    TextSpan(
      children: [
        TextSpan(text: '$label '),
        TextSpan(
          text: '${worker[field] ?? 0}',
          style: TextStyle(color: ink, fontWeight: FontWeight.w800, fontSize: 14),
        ),
      ],
    ),
    style: const TextStyle(color: Color(0xFF53647A), fontSize: 12),
  );

  Widget _stats() => Semantics(
    label: workerRatingSummary(worker),
    excludeSemantics: true,
    child: Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 8,
      runSpacing: 4,
      children: [
        _stat('rating', 'Рейтинг', GpmColors.graphite),
        _stat('success_requests', 'Успешно', GpmColors.business),
        _stat('fail_requests', 'Не справился',
            (worker['fail_requests'] ?? 0) == 0 ? GpmColors.graphite : GpmColors.redInk),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(bottom: 10),
    elevation: 0,
    color: GpmColors.surface,
    clipBehavior: Clip.antiAlias,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(16),
      side: const BorderSide(color: GpmColors.softLine),
    ),
    child: InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(13, 12, 12, 11),
        child: LayoutBuilder(
          builder: (context, box) {
            final wide = box.maxWidth >= 48 * MediaQuery.textScalerOf(context).scale(15);
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Expanded(child: _identity()),
                    if (wide) ...[
                      const SizedBox(width: 24),
                      Expanded(child: _stats()),
                    ],
                    const SizedBox(width: 6),
                    const Icon(Icons.chevron_right, size: 19, color: GpmColors.muted),
                  ],
                ),
                if (!wide) ...[
                  const Divider(height: 18, color: GpmColors.softLine),
                  _stats(),
                ],
              ],
            );
          },
        ),
      ),
    ),
  );
}
