class Gitlab < Formula
  desc "Experimental native GitLab FOSS installer for Intel macOS"
  homepage "https://github.com/xarpen/homebrew-gitlab"
  license "MIT"
  head "https://github.com/xarpen/homebrew-gitlab.git", branch: "master"

  depends_on arch: :x86_64
  depends_on :macos
  depends_on "git"
  depends_on "python@3.13"
  depends_on "caddy" => :optional

  conflicts_with "gitlab-gem", because: "both install a gitlab executable"

  def install
    # The HEAD download is this small tap, not GitLab itself.
    # Prepare/build will fetch the pinned upstream release outside the Cellar.
    libexec.install "gitlab", "macos", "patches", "README.md", "LICENSE"
    (bin/"gitlab").write <<~SH
      #!/bin/sh
      exec "#{Formula["python@3.13"].opt_bin}/python3.13" "#{libexec}/gitlab" "$@"
    SH
    File.symlink "gitlab", bin/"gitlab-native"
  end

  def caveats
    <<~EOS
      Experimental Intel macOS source installer; not production-ready.
      Install native build dependencies:
        brew bundle --no-upgrade --file=#{opt_libexec}/macos/Brewfile
      Check the environment and prepare a private local test instance:
        gitlab doctor
        gitlab install
      Existing ~/.gitlab-native instances are preserved and detected automatically.
      Optional LAN access (requires Caddy; trusted networks only):
        brew install caddy
        gitlab configure --lan
      Review #{opt_libexec}/README.md. Never use production data.
    EOS
  end

  test do
    assert_match "Upstream commit:", shell_output("#{bin}/gitlab version")
    assert_match "Installer SHA256:", shell_output("#{bin}/gitlab version")
    assert_match "usage: gitlab ", shell_output("#{bin}/gitlab --help")
    assert_match "plan-upgrade", shell_output("#{bin}/gitlab --help")
    assert_match "restart", shell_output("#{bin}/gitlab --help")
    assert_match "--lan", shell_output("#{bin}/gitlab configure --help")
    assert_match "--domain", shell_output("#{bin}/gitlab configure --help")
    assert_match "--https-port", shell_output("#{bin}/gitlab configure --help")
    assert_match "--alias", shell_output("#{bin}/gitlab configure --help")
    assert_match "--alias-tls", shell_output("#{bin}/gitlab configure --help")
    assert_equal shell_output("#{bin}/gitlab version"), shell_output("#{bin}/gitlab-native version")
  end
end
