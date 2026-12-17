String? validateOrderStart(DateTime scheduledAt) {
  final now = DateTime.now();
  if (!scheduledAt.isAfter(now)) {
    return 'Дата и время уже прошли. Укажите новые.';
  }
  if (scheduledAt.isBefore(now.add(const Duration(hours: 1)))) {
    return 'Выберите время не раньше чем через час.';
  }
  return null;
}
