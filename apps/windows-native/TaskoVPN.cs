using System;
using System.Diagnostics;
using System.Drawing;
using System.Net;
using System.Windows.Forms;

namespace TaskoVPN
{
    internal static class Brand
    {
        public const string Background = "#090D16";
        public const string Card = "#111827";
        public const string Accent = "#10B981";
        public const string Api = "https://vpn-auth.de1.netrun.io";
        public const string Releases = "https://github.com/murshahsinov-bit/tasko-vpn-releases/releases/latest";
        public const string Incy = "https://incy.app";
        public const string Bot = "https://t.me/taskovpnbot";
        public const string Channel = "https://t.me/taskovpn_official";
    }

    internal sealed class MainForm : Form
    {
        private readonly Label _status;

        public MainForm()
        {
            Text = "TASKO VPN";
            Width = 520;
            Height = 620;
            MinimumSize = new Size(460, 560);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = ColorTranslator.FromHtml(Brand.Background);
            ForeColor = Color.FromArgb(232, 237, 246);
            Font = new Font("Segoe UI", 10F);

            var header = new Label
            {
                Text = "TASKO VPN",
                Font = new Font("Segoe UI", 24F, FontStyle.Bold),
                Location = new Point(28, 24),
                Size = new Size(440, 44)
            };
            var note = new Label
            {
                Text = "Клиенты, подписка и кабинет в одном месте",
                ForeColor = Color.FromArgb(154, 166, 186),
                Location = new Point(28, 68),
                Size = new Size(440, 24)
            };
            _status = new Label
            {
                Text = "Проверяем доступность API…",
                ForeColor = ColorTranslator.FromHtml(Brand.Accent),
                Location = new Point(28, 108),
                Size = new Size(440, 24)
            };

            Controls.Add(header);
            Controls.Add(note);
            Controls.Add(_status);

            int y = 148;
            AddCard("Android", "Фирменный APK и INCY", y,
                new[] { "APK", "INCY" },
                new[] { Brand.Api + "/download", Brand.Incy });
            y += 92;
            AddCard("Desktop", "Windows, Linux, macOS", y,
                new[] { "Windows", "Linux", "macOS" },
                new[] { Brand.Releases, Brand.Releases, Brand.Releases });
            y += 92;
            AddCard("iPhone / iPad", "INCY или фирменный IPA", y,
                new[] { "INCY", "IPA" },
                new[] { Brand.Incy, Brand.Releases });
            y += 92;
            AddCard("Поддержка", "Бот и канал", y,
                new[] { "Бот", "Канал" },
                new[] { Brand.Bot, Brand.Channel });

            Load += (sender, args) => CheckApi();
        }

        private void AddCard(string title, string description, int y, string[] labels, string[] urls)
        {
            var card = new Panel
            {
                Location = new Point(24, y),
                Size = new Size(456, 80),
                BackColor = ColorTranslator.FromHtml(Brand.Card)
            };
            card.Controls.Add(new Label
            {
                Text = title,
                Font = new Font("Segoe UI", 12F, FontStyle.Bold),
                Location = new Point(16, 10),
                Size = new Size(200, 22)
            });
            card.Controls.Add(new Label
            {
                Text = description,
                ForeColor = Color.FromArgb(154, 166, 186),
                Location = new Point(16, 34),
                Size = new Size(200, 24)
            });

            int x = 222;
            for (int i = 0; i < labels.Length; i++)
            {
                var url = urls[i];
                var button = new Button
                {
                    Text = labels[i],
                    Tag = url,
                    Width = 72,
                    Height = 34,
                    Location = new Point(x, 23),
                    FlatStyle = FlatStyle.Flat,
                    BackColor = ColorTranslator.FromHtml(Brand.Accent),
                    ForeColor = ColorTranslator.FromHtml(Brand.Background)
                };
                button.FlatAppearance.BorderSize = 0;
                button.Click += (sender, args) => Open((string)((Button)sender).Tag);
                card.Controls.Add(button);
                x += 78;
            }
            Controls.Add(card);
        }

        private static void Open(string url)
        {
            try
            {
                System.Diagnostics.Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception error)
            {
                MessageBox.Show("Не удалось открыть ссылку: " + error.Message, "TASKO VPN");
            }
        }

        private void CheckApi()
        {
            try
            {
                var request = (HttpWebRequest)WebRequest.Create(Brand.Api + "/healthz");
                request.Timeout = 4000;
                request.ReadWriteTimeout = 4000;
                using (var response = (HttpWebResponse)request.GetResponse())
                {
                    _status.Text = response.StatusCode == HttpStatusCode.OK
                        ? "API доступно — можно получать подписку в боте"
                        : "API ответил кодом " + (int)response.StatusCode;
                }
            }
            catch (Exception)
            {
                _status.Text = "Основной API недоступен — доступны запасные домены";
            }
        }
    }

    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }
}
