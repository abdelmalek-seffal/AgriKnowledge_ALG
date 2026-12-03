#include <iostream>
#include <opencv2/opencv.hpp>
int main(int argc, char** argv) {
    if (argc < 2) { std::cerr << "Usage: cv_probe <image-path>\n"; return 2; }
    cv::Mat image = cv::imread(argv[1], cv::IMREAD_COLOR);
    if (image.empty()) { std::cerr << "Cannot read image\n"; return 1; }
    cv::Scalar mean = cv::mean(image);
    std::cout << "width=" << image.cols << " height=" << image.rows
              << " channels=" << image.channels()
              << " mean_bgr=" << mean[0] << "," << mean[1] << "," << mean[2] << "\n";
    return 0;
}
