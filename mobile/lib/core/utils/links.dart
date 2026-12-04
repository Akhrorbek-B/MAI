import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../config/env.dart';
import '../widgets/app_widgets.dart';

/// Huquqiy sahifalar backend bilan bir manzilda: `https://SERVER/privacy` va h.k.
/// (Google Play listingida ham aynan shu havolalar ko'rsatiladi)
abstract final class LegalLinks {
  static final String _origin = Uri.parse(Env.apiBaseUrl).origin;

  static Uri get privacy => Uri.parse('$_origin/privacy');
  static Uri get terms => Uri.parse('$_origin/terms');
  static Uri get deleteAccount => Uri.parse('$_origin/delete-account');
}

/// Havolani ilova ichidagi brauzer oynasida ochadi (Custom Tabs) — foydalanuvchi ilovadan chiqib ketmaydi
Future<void> openLink(BuildContext context, Uri uri) async {
  var ok = false;
  try {
    ok = await launchUrl(uri, mode: LaunchMode.inAppBrowserView);
  } on Object {
    ok = false;
  }
  if (!ok && context.mounted) showSnack(context, "Sahifani ochib bo'lmadi. Brauzerda oching: $uri", error: true);
}
