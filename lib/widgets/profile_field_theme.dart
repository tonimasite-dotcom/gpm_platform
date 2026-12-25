import 'package:flutter/material.dart';

import '../theme/gpm_theme.dart';

/// Dense outlines for editable profiles. A minimum, not a fixed height,
/// leaves room for multiline notes, validation errors and larger fonts.
class ProfileForm extends StatelessWidget {
  const ProfileForm({
    super.key,
    required this.formKey,
    required this.child,
    this.maxWidth,
  });

  final GlobalKey<FormState> formKey;
  final double? maxWidth;

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const outline = OutlineInputBorder(
      borderRadius: BorderRadius.all(Radius.circular(12)),
      borderSide: BorderSide(color: GpmColors.line),
    );
    final fields = theme.inputDecorationTheme.copyWith(
      filled: true,
      fillColor: GpmColors.surface,
      isDense: true,
      constraints: const BoxConstraints(minHeight: 48),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      labelStyle: const TextStyle(
        fontSize: 15,
        fontWeight: FontWeight.w500,
        color: Color(0xFF53647A),
      ),
      floatingLabelStyle: WidgetStateTextStyle.resolveWith((states) {
        final error = states.contains(WidgetState.error);
        final active = states.contains(WidgetState.focused);
        return TextStyle(
          fontSize: 16,
          fontWeight: FontWeight.w600,
          color: error
              ? theme.colorScheme.error
              : active ? GpmColors.business : const Color(0xFF485B70),
        );
      }),
      hintStyle: const TextStyle(color: GpmColors.muted, fontSize: 14),
      errorMaxLines: 3,
      border: outline,
      enabledBorder: outline,
      focusedBorder: outline.copyWith(
        borderSide: const BorderSide(color: GpmColors.business, width: 1.6),
      ),
      errorBorder: outline.copyWith(
        borderSide: BorderSide(color: theme.colorScheme.error),
      ),
      focusedErrorBorder: outline.copyWith(
        borderSide: BorderSide(color: theme.colorScheme.error, width: 1.6),
      ),
    );
    final form = Theme(
      data: theme.copyWith(inputDecorationTheme: fields),
      child: Form(key: formKey, child: child),
    );
    if (maxWidth == null) return form;
    return Center(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth!),
        child: form,
      ),
    );
  }
}
