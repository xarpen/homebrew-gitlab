class GitlabNative < Formula
  desc "Experimental native GitLab FOSS installer for Intel macOS"
  homepage "https://github.com/xarpen/homebrew-gitlab"
  license "MIT"
  head "https://github.com/xarpen/homebrew-gitlab.git", branch: "master"

  depends_on arch: :x86_64
  depends_on :macos
  depends_on "git"
  depends_on "python@3.13"

  def install
    # The HEAD download is this small tap, not GitLab itself.
    # Prepare/build will fetch the pinned upstream release outside the Cellar.
    libexec.install "macos", "patches", "README.md", "LICENSE"
    (bin/"gitlab-native").write <<~SH
      #!/bin/sh
      exec "#{Formula["python@3.13"].opt_bin}/python3.13" "#{libexec}/macos/gitlab-native" "$@"
    SH
  end

  def caveats
    <<~EOS
      Experimental source installer; not a working production package yet.
      Install native build dependencies:
        brew bundle --no-upgrade --file=#{opt_libexec}/macos/Brewfile
      Check the environment and prepare a disposable local instance:
        gitlab-native doctor
        gitlab-native install
      Review #{opt_libexec}/README.md. Never use production data.
    EOS
  end

  test do
    assert_match "Upstream commit:", shell_output("#{bin}/gitlab-native version")
    assert_match "Installer SHA256:", shell_output("#{bin}/gitlab-native version")
    assert_match "plan-upgrade", shell_output("#{bin}/gitlab-native --help")
  end
end
