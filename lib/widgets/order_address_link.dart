import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../theme/gpm_theme.dart';

class OrderAddressLink extends StatelessWidget {
  const OrderAddressLink({
    super.key,
    required this.order,
    this.prefix = '',
    this.maxLines,
  });

  final Map<String, dynamic> order;
  final String prefix;
  final int? maxLines;

  @override
  Widget build(BuildContext context) {
    final address = order['address']?.toString().trim() ?? '';
    if (address.isEmpty) return const SizedBox.shrink();

    final city = order['city']?.toString().trim() ?? '';
    final query = [
      if (city.isNotEmpty && !address.toLowerCase().contains(city.toLowerCase()))
        city,
      address,
    ].join(', ');
    final mapsUri = Uri.https('yandex.ru', '/maps/', {'text': query});

    return Semantics(
      link: true,
      child: InkWell(
        onTap: () async {
          try {
            if (await launchUrl(mapsUri, webOnlyWindowName: '_blank')) return;
          } catch (_) {
            // Keep the address visible and report the failed launch below.
          }
          if (!context.mounted) return;
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Не удалось открыть карту')),
          );
        },
        child: Text(
          '$prefix$address',
          maxLines: maxLines,
          overflow: maxLines == null ? null : TextOverflow.ellipsis,
          style: const TextStyle(
            color: GpmColors.business,
            fontWeight: FontWeight.w600,
            decoration: TextDecoration.underline,
            decorationThickness: 0.7,
          ),
        ),
      ),
    );
  }
}
