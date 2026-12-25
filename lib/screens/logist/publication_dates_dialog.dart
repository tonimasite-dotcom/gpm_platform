import 'package:flutter/material.dart';

import '../../theme/gpm_theme.dart';
import '../../utils/date_time_input_formatters.dart';

/// Both entry modes edit the same inclusive local calendar range.
class PublicationDatesDialog extends StatefulWidget {
  const PublicationDatesDialog({super.key, this.initial});

  final DateTimeRange? initial;

  @override
  State<PublicationDatesDialog> createState() => _PublicationDatesDialogState();
}

class _PublicationDatesDialogState extends State<PublicationDatesDialog> {
  static final _first = DateTime(2000);
  static final _last = DateTime(2100, 12, 31);
  late final _from = TextEditingController(text: _format(widget.initial?.start));
  late final _to = TextEditingController(text: _format(widget.initial?.end));
  String? _error;

  String _format(DateTime? date) => date == null
      ? ''
      : '${date.day.toString().padLeft(2, '0')}.'
          '${date.month.toString().padLeft(2, '0')}.${date.year}';

  @override
  void dispose() {
    _from.dispose();
    _to.dispose();
    super.dispose();
  }

  DateTime? _date(String text) {
    final parts = text.split('.');
    if (text.length != 10 || parts.length != 3) return null;
    final date = DateTime(
      int.tryParse(parts[2]) ?? 0,
      int.tryParse(parts[1]) ?? 0,
      int.tryParse(parts[0]) ?? 0,
    );
    // DateTime normalizes 31 February into March. Reject such input.
    if (_format(date) != text || date.isBefore(_first) || date.isAfter(_last)) {
      return null;
    }
    return date;
  }

  DateTimeRange? _range({bool validate = false}) {
    final start = _date(_from.text);
    final end = _date(_to.text);
    if (start != null && end != null && !end.isBefore(start)) {
      return DateTimeRange(start: start, end: end);
    }
    if (validate) {
      setState(() {
        _error = start == null || end == null
            ? 'Проверьте даты в формате ДД.ММ.ГГГГ (2000–2100)'
            : 'Конец периода раньше начала';
      });
    }
    return null;
  }

  void _apply() {
    final picked = _range(validate: true);
    if (picked != null) Navigator.of(context).pop(picked);
  }

  Future<void> _calendar() async {
    FocusScope.of(context).unfocus();
    final picked = await showDateRangePicker(
      context: context,
      firstDate: _first,
      lastDate: _last,
      initialDateRange: _range() ?? widget.initial,
      initialEntryMode: DatePickerEntryMode.calendarOnly,
      helpText: 'Дата публикации',
      cancelText: 'Отмена',
      saveText: 'Применить',
    );
    if (mounted && picked != null) Navigator.of(context).pop(picked);
  }

  Widget _input(bool start) {
    const outline = OutlineInputBorder(
      borderRadius: BorderRadius.all(Radius.circular(12)),
      borderSide: BorderSide(color: Color(0xFFBCDAD4)),
    );
    return TextField(
      controller: start ? _from : _to,
      keyboardType: TextInputType.number,
      inputFormatters: dateAutoSeparatorFormatters,
      textInputAction: start ? TextInputAction.next : TextInputAction.done,
      onSubmitted: start ? null : (_) => _apply(),
      onChanged: (_) {
        if (_error != null) setState(() => _error = null);
      },
      style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
      decoration: InputDecoration(
        labelText: start ? 'С даты' : 'По дату',
        floatingLabelBehavior: FloatingLabelBehavior.always,
        floatingLabelStyle: const TextStyle(
          fontSize: 16,
          fontWeight: FontWeight.w700,
          color: GpmColors.business,
        ),
        hintText: 'ДД.ММ.ГГГГ',
        hintStyle: const TextStyle(fontSize: 14, color: GpmColors.muted),
        filled: true,
        fillColor: GpmColors.surface,
        isDense: true,
        constraints: const BoxConstraints(minHeight: 48),
        contentPadding: const EdgeInsets.symmetric(horizontal: 11, vertical: 12),
        enabledBorder: outline,
        focusedBorder: outline.copyWith(
          borderSide: const BorderSide(color: GpmColors.business, width: 1.6),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final em = MediaQuery.textScalerOf(context).scale(15);
    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 16),
      constraints: const BoxConstraints(maxWidth: 416),
      backgroundColor: const Color(0xFFEBF8F5),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 10),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Дата публикации',
                        style: TextStyle(
                          color: GpmColors.business,
                          fontWeight: FontWeight.w600,
                          fontSize: 12,
                        ),
                      ),
                      Text(
                        'Диапазон дат',
                        style: TextStyle(
                          fontWeight: FontWeight.w800,
                          fontSize: 18,
                          color: GpmColors.graphite,
                        ),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  onPressed: _calendar,
                  tooltip: 'Открыть календарь',
                  style: IconButton.styleFrom(
                    backgroundColor: GpmColors.surface,
                    foregroundColor: GpmColors.business,
                  ),
                  icon: const Icon(Icons.calendar_month_outlined, size: 21),
                ),
              ],
            ),
            const SizedBox(height: 16),
            LayoutBuilder(
              builder: (context, box) {
                if (box.maxWidth < 14 * em + 54) {
                  return Column(
                    children: [
                      _input(true),
                      const SizedBox(height: 14),
                      _input(false),
                    ],
                  );
                }
                return Row(
                  children: [
                    Expanded(child: _input(true)),
                    const SizedBox(width: 10),
                    Expanded(child: _input(false)),
                  ],
                );
              },
            ),
            if (_error != null)
              Semantics(
                liveRegion: true,
                child: Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(_error!, style: const TextStyle(color: GpmColors.redInk)),
                ),
              ),
            const SizedBox(height: 10),
            Wrap(
              alignment: WrapAlignment.end,
              spacing: 8,
              children: [
                TextButton(
                  onPressed: () => Navigator.of(context).pop(),
                  child: const Text('Отмена'),
                ),
                FilledButton(
                  onPressed: _apply,
                  style: FilledButton.styleFrom(
                    backgroundColor: GpmColors.business,
                    padding: const EdgeInsets.symmetric(horizontal: 20),
                  ),
                  child: const Text('Применить'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
