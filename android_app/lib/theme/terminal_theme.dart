// ignore: deprecated_member_use
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

class TerminalColors {
  static const Color bg = Color(0xFF0A0E17);
  static const Color surface = Color(0xFF111827);
  static const Color surfaceElevated = Color(0xFF182235);
  static const Color border = Color(0xFF243047);
  static const Color textPrimary = Color(0xFFF1F5F9);
  static const Color textSecondary = Color(0xFF94A3B8);
  static const Color textMuted = Color(0xFF64748B);

  static const Color profit = Color(0xFF10B981);
  static const Color loss = Color(0xFFEF4444);
  static const Color accent = Color(0xFF38BDF8);
  static const Color warning = Color(0xFFF59E0B);
  static const Color purple = Color(0xFFA78BFA);
}

class TerminalTheme {
  static ThemeData build() {
    const colorScheme = ColorScheme.dark(
      brightness: Brightness.dark,
      primary: TerminalColors.accent,
      onPrimary: Color(0xFF05131F),
      secondary: TerminalColors.profit,
      onSecondary: Color(0xFF031911),
      error: TerminalColors.loss,
      onError: Colors.white,
      surface: TerminalColors.surface,
      onSurface: TerminalColors.textPrimary,
    );

    return ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      colorScheme: colorScheme,
      scaffoldBackgroundColor: TerminalColors.bg,
      cardColor: TerminalColors.surface,
      dividerColor: TerminalColors.border,
      cardTheme: CardThemeData(
        color: TerminalColors.surface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: const BorderSide(color: TerminalColors.border, width: 1),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: TerminalColors.bg,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: const BorderSide(color: TerminalColors.border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: const BorderSide(color: TerminalColors.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: const BorderSide(color: TerminalColors.accent, width: 1.5),
        ),
        contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        labelStyle: const TextStyle(color: TerminalColors.textSecondary),
      ),
      navigationRailTheme: const NavigationRailThemeData(
        backgroundColor: TerminalColors.surface,
        selectedIconTheme: IconThemeData(color: TerminalColors.accent),
        unselectedIconTheme: IconThemeData(color: TerminalColors.textSecondary),
        selectedLabelTextStyle: TextStyle(
          color: TerminalColors.textPrimary,
          fontWeight: FontWeight.w600,
          fontSize: 13,
        ),
        unselectedLabelTextStyle: TextStyle(
          color: TerminalColors.textSecondary,
          fontSize: 13,
        ),
        indicatorColor: Color(0x2638BDF8),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: TerminalColors.surface,
        indicatorColor: const Color(0x2638BDF8),
        labelTextStyle: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return TextStyle(
            fontSize: 11,
            fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
            color: selected
                ? TerminalColors.textPrimary
                : TerminalColors.textSecondary,
          );
        }),
      ),
    );
  }

  static TextStyle tabularStyle({
    double fontSize = 14,
    FontWeight fontWeight = FontWeight.w600,
    Color color = TerminalColors.textPrimary,
  }) {
    return TextStyle(
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      fontFeatures: const [FontFeature.tabularFigures()],
    );
  }
}

class TerminalFormatters {
  static final NumberFormat _usdFormat = NumberFormat.currency(
    locale: 'en_US',
    symbol: r'$',
    decimalDigits: 2,
  );

  static String usd(double value, {bool showSign = false}) {
    final absFormatted = _usdFormat.format(value.abs());
    if (value < 0) return '-$absFormatted';
    if (showSign && value > 0) return '+$absFormatted';
    return absFormatted;
  }

  static String price(double value) {
    if (value >= 1000) return _usdFormat.format(value);
    if (value >= 1) return '\$${value.toStringAsFixed(2)}';
    return '\$${value.toStringAsFixed(4)}';
  }

  static String pct(double value, {bool showSign = true}) {
    final sign = showSign && value > 0 ? '+' : '';
    return '$sign${value.toStringAsFixed(2)}%';
  }

  static String qty(double value) {
    if (value >= 100) return value.toStringAsFixed(2);
    if (value >= 1) return value.toStringAsFixed(3);
    return value.toStringAsFixed(4);
  }

  static String timeShort(DateTime dt) {
    final local = dt.toLocal();
    return DateFormat('HH:mm:ss').format(local);
  }

  static String dateTimeShort(DateTime dt) {
    final local = dt.toLocal();
    return DateFormat('dd/MM HH:mm').format(local);
  }
}
